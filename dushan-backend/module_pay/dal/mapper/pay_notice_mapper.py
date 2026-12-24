from __future__ import annotations

from framework.starter_di.public import mapper
from module_pay.dal.dataobject.pay_notice_do import PayNoticeDO
from module_pay.dal.mapper.pay_task_mapper import PayTaskMapper


@mapper()
class PayNoticeMapper(PayTaskMapper[PayNoticeDO]):
    def __init__(self) -> None:
        super().__init__(PayNoticeDO)

    async def by_event(self, event_no: str, *, lock: bool = False) -> PayNoticeDO | None:
        return await self.find(PayNoticeDO.event_no == event_no, lock=lock)

    async def by_order_event(
        self, order_id: int, event_type: str, *, lock: bool = False
    ) -> PayNoticeDO | None:
        return await self.find(
            PayNoticeDO.order_id == order_id, PayNoticeDO.event_type == event_type, lock=lock
        )

    deadline = PayNoticeDO.next_at
    counter = PayNoticeDO.attempts
    active_states = ("PENDING", "RETRY", "RUNNING", "UNKNOWN")
    transition_fields = frozenset({"state", "last_code", "next_at", "done_at"})
