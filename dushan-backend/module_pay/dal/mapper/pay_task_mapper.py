from collections.abc import Mapping
from datetime import datetime
from typing import TypeVar

from sqlalchemy import and_, case, func, or_, select
from sqlalchemy.orm import InstrumentedAttribute

from module_pay.dal.dataobject.pay_attempt_do import PayAttemptDO
from module_pay.dal.dataobject.pay_notice_do import PayNoticeDO
from module_pay.dal.dataobject.pay_refund_do import PayRefundDO
from module_pay.dal.mapper.pay_mapper import PayMapper

T = TypeVar("T", PayAttemptDO, PayRefundDO, PayNoticeDO)


class PayTaskMapper(PayMapper[T]):
    """查单、查退、通知共用到期领取。失效租约转待核，不能重放外部写入。"""

    deadline: InstrumentedAttribute[datetime | None]
    counter: InstrumentedAttribute[int]
    active_states: tuple[str, ...]
    transition_fields: frozenset[str]

    def _due(self, now: datetime):
        row = self.model
        return and_(
            row.state.in_(self.active_states),
            or_(
                and_(row.lease_token.is_(None), type(self).deadline <= now),
                row.lease_until <= now,
            ),
        )

    async def due(self, now: datetime, limit: int) -> list[T]:
        row = self.model
        stmt = (
            select(row)
            .where(self._due(now))
            .order_by(func.coalesce(row.lease_until, type(self).deadline), row.id)
            .limit(limit)
        )
        return list((await self.read_from_primary(stmt)).scalars())

    async def claim_send(
        self,
        identifier: int,
        version: int,
        state: str,
        *,
        token: str,
        now: datetime,
        until: datetime,
    ) -> bool:
        """发送领取不计入查证次数。回滚后同一版本可以再领，令牌不能复用。"""
        row = self.model
        if row is PayNoticeDO or not (
            state == "PREPARED" or row is PayRefundDO and state == "FAILED"
        ):
            raise ValueError("pay.task.transition")
        if until <= now or not 1 <= len(token) <= 32:
            raise ValueError("pay.lease.invalid")
        return (
            await self.update_by_condition(
                {
                    "state": "SENDING",
                    "lease_token": token,
                    "lease_until": until,
                    "next_check_at": until,
                    "last_code": None,
                    "version": version + 1,
                },
                row.id == identifier,
                row.version == version,
                row.state == state,
                row.lease_token.is_(None),
            )
            == 1
        )

    async def expire_send(
        self, identifier: int, version: int, *, token: str, now: datetime
    ) -> bool:
        """独立回调接管已过期的发送，原号立即可查，不计入主动查证次数。"""
        row = self.model
        if row is PayNoticeDO or not token:
            raise ValueError("pay.lease.invalid")
        return (
            await self.update_by_condition(
                {
                    "state": "UNKNOWN",
                    "lease_token": None,
                    "lease_until": None,
                    "next_check_at": now,
                    "version": version + 1,
                },
                row.id == identifier,
                row.version == version,
                row.state == "SENDING",
                row.lease_token == token,
                row.lease_until <= now,
            )
            == 1
        )

    async def claim(
        self,
        identifier: int,
        version: int,
        state: str,
        *,
        token: str,
        now: datetime,
        until: datetime,
    ) -> bool:
        if until <= now or not 1 <= len(token) <= 32:
            raise ValueError("pay.lease.invalid")
        row = self.model
        claimed = "RUNNING" if row is PayNoticeDO else state
        return (
            await self.update_by_condition(
                {
                    "state": case((row.lease_token.is_not(None), "UNKNOWN"), else_=claimed),
                    "lease_token": token,
                    "lease_until": until,
                    "version": version + 1,
                    type(self).counter.key: type(self).counter + 1,
                    type(self).deadline.key: None,
                },
                row.id == identifier,
                row.version == version,
                row.state == state,
                self._due(now),
            )
            == 1
        )

    async def transition(
        self,
        identifier: int,
        version: int,
        state: str,
        values: Mapping[str, object],
        *,
        token: str | None,
        now: datetime,
    ) -> bool:
        """无租约的调用明确传 None。认领者须在租约内凭原令牌提交。"""
        if not values or values.keys() - self.transition_fields:
            raise ValueError("pay.task.transition")
        row = self.model
        guard = (
            row.lease_token.is_(None)
            if token is None
            else and_(row.lease_token == token, row.lease_until > now)
        )
        return (
            await self.update_by_condition(
                {**values, "lease_token": None, "lease_until": None, "version": version + 1},
                row.id == identifier,
                row.state == state,
                row.version == version,
                guard,
            )
            == 1
        )
