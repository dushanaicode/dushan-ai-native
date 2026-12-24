from __future__ import annotations

from datetime import datetime

from sqlalchemy import select

from framework.starter_database.exception.transaction_outcome import TransactionOutcome
from framework.starter_di.public import mapper
from module_pay.dal.dataobject.pay_notice_log_do import PayNoticeLogDO
from module_pay.dal.mapper.pay_mapper import PayMapper


@mapper()
class PayNoticeLogMapper(PayMapper[PayNoticeLogDO]):
    def __init__(self) -> None:
        super().__init__(PayNoticeLogDO)

    async def by_attempt(
        self, notice_id: int, attempt_no: int, *, lock: bool = False
    ) -> PayNoticeLogDO | None:
        return await self.find(
            PayNoticeLogDO.notice_id == notice_id,
            PayNoticeLogDO.attempt_no == attempt_no,
            lock=lock,
        )

    async def finish(
        self,
        identifier: int,
        finished_at: datetime,
        outcome: TransactionOutcome,
        result_code: str | None,
    ) -> bool:
        return (
            await self.update_by_condition(
                {"finished_at": finished_at, "outcome": outcome.value, "result_code": result_code},
                PayNoticeLogDO.id == identifier,
                PayNoticeLogDO.finished_at.is_(None),
            )
            == 1
        )

    async def for_notice(self, notice_id: int, *, lock: bool = False) -> list[PayNoticeLogDO]:
        stmt = (
            select(PayNoticeLogDO)
            .where(PayNoticeLogDO.notice_id == notice_id)
            .order_by(PayNoticeLogDO.attempt_no)
        )
        if lock:
            stmt = stmt.with_for_update().execution_options(populate_existing=True)
            return list((await self.execute(stmt)).scalars())
        return list((await self.read_from_primary(stmt)).scalars())
