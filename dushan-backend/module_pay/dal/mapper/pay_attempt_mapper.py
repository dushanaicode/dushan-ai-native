from __future__ import annotations

from sqlalchemy import select

from framework.starter_di.public import mapper
from module_pay.dal.dataobject.pay_attempt_do import PayAttemptDO
from module_pay.dal.mapper.pay_task_mapper import PayTaskMapper


@mapper()
class PayAttemptMapper(PayTaskMapper[PayAttemptDO]):
    def __init__(self) -> None:
        super().__init__(PayAttemptDO)

    async def by_sequence(
        self, order_id: int, seq_no: int, *, lock: bool = False
    ) -> PayAttemptDO | None:
        return await self.find(
            PayAttemptDO.order_id == order_id, PayAttemptDO.seq_no == seq_no, lock=lock
        )

    async def by_request(
        self, order_id: int, request_key: str, *, lock: bool = False
    ) -> PayAttemptDO | None:
        return await self.find(
            PayAttemptDO.order_id == order_id, PayAttemptDO.request_key == request_key, lock=lock
        )

    async def by_out_trade_no(
        self, out_trade_no: str, *, lock: bool = False
    ) -> PayAttemptDO | None:
        return await self.find(PayAttemptDO.out_trade_no == out_trade_no, lock=lock)

    deadline = PayAttemptDO.next_check_at
    counter = PayAttemptDO.check_count
    active_states = ("PREPARED", "SENDING", "WAITING", "CLOSING", "UNKNOWN")
    transition_fields = frozenset({"state", "last_code", "next_check_at"})

    async def for_order(self, order_id: int) -> list[PayAttemptDO]:
        stmt = (
            select(PayAttemptDO)
            .where(PayAttemptDO.order_id == order_id)
            .order_by(PayAttemptDO.seq_no)
        )
        return list((await self.read_from_primary(stmt)).scalars())
