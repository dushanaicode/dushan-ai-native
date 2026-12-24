from __future__ import annotations

from collections.abc import Mapping
from datetime import datetime

from sqlalchemy import select

from framework.common.page import PageQuery, PageResult
from framework.starter_di.public import mapper
from module_pay.dal.dataobject.pay_order_do import PayOrderDO
from module_pay.dal.mapper.pay_mapper import PayMapper


@mapper()
class PayOrderMapper(PayMapper[PayOrderDO]):
    def __init__(self) -> None:
        super().__init__(PayOrderDO)

    async def id_by_business(self, app_id: int, biz_no: str) -> int | None:
        stmt = select(PayOrderDO.id).where(PayOrderDO.app_id == app_id, PayOrderDO.biz_no == biz_no)
        return (await self.read_from_primary(stmt)).scalar_one_or_none()

    async def by_business(self, app_id: int, biz_no: str) -> PayOrderDO | None:
        return await self.find(PayOrderDO.app_id == app_id, PayOrderDO.biz_no == biz_no)

    async def by_member(
        self, identifier: int, member_id: int, *, lock: bool = False
    ) -> PayOrderDO | None:
        return await self.find(
            PayOrderDO.id == identifier, PayOrderDO.member_id == member_id, lock=lock
        )

    async def open_page(self, member_id: int, query: PageQuery) -> PageResult[PayOrderDO]:
        stmt = (
            select(PayOrderDO)
            .where(PayOrderDO.member_id == member_id, PayOrderDO.state == "OPEN")
            .order_by(PayOrderDO.create_time.desc(), PayOrderDO.id.desc())
        )
        async with self.session_provider.read_session(force_primary=True) as session:
            return await self.paginator.paginate_query(session, stmt, query)

    async def due(self, now: datetime, limit: int) -> list[PayOrderDO]:
        stmt = (
            select(PayOrderDO)
            .where(
                PayOrderDO.state.in_(("OPEN", "CLOSING")),
                PayOrderDO.expires_at <= now,
                PayOrderDO.review_code.is_(None),
            )
            .order_by(PayOrderDO.expires_at, PayOrderDO.id)
            .limit(limit)
        )
        return list((await self.read_from_primary(stmt)).scalars())

    async def transition(
        self, identifier: int, version: int, state: str, values: Mapping[str, object]
    ) -> bool:
        if not values or values.keys() - {
            "state",
            "paid_seq",
            "paid_at",
            "closed_at",
            "review_code",
            "attempt_count",
        }:
            raise ValueError("pay.order.transition")
        return (
            await self.update_by_condition(
                {**values, "version": version + 1},
                PayOrderDO.id == identifier,
                PayOrderDO.version == version,
                PayOrderDO.state == state,
            )
            == 1
        )
