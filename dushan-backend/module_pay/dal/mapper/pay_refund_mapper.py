from __future__ import annotations

from sqlalchemy import select

from framework.starter_di.public import mapper
from module_pay.dal.dataobject.pay_attempt_do import PayAttemptDO
from module_pay.dal.dataobject.pay_order_do import PayOrderDO
from module_pay.dal.dataobject.pay_receipt_do import PayReceiptDO
from module_pay.dal.dataobject.pay_refund_do import PayRefundDO
from module_pay.dal.mapper.pay_task_mapper import PayTaskMapper


@mapper()
class PayRefundMapper(PayTaskMapper[PayRefundDO]):
    def __init__(self) -> None:
        super().__init__(PayRefundDO)

    async def by_business(
        self, app_id: int, biz_refund_no: str, *, lock: bool = False
    ) -> PayRefundDO | None:
        return await self.find(
            PayRefundDO.app_id == app_id, PayRefundDO.biz_refund_no == biz_refund_no, lock=lock
        )

    async def by_out_refund_no(
        self, out_refund_no: str, *, lock: bool = False
    ) -> PayRefundDO | None:
        return await self.find(PayRefundDO.out_refund_no == out_refund_no, lock=lock)

    async def id_by_receipt(self, receipt_id: int) -> int | None:
        stmt = select(PayRefundDO.id).where(PayRefundDO.receipt_id == receipt_id)
        return (await self.read_from_primary(stmt)).scalar_one_or_none()

    async def by_receipt(self, receipt_id: int, *, lock: bool = False) -> PayRefundDO | None:
        return await self.find(PayRefundDO.receipt_id == receipt_id, lock=lock)

    deadline = PayRefundDO.next_check_at
    counter = PayRefundDO.check_count
    active_states = ("PREPARED", "SENDING", "PROCESSING", "UNKNOWN")
    transition_fields = frozenset(
        {"state", "last_code", "next_check_at", "channel_refund_no", "refunded_at"}
    )

    async def by_member(self, identifier: int, member_id: int) -> PayRefundDO | None:
        stmt = (
            select(PayRefundDO)
            .join(PayReceiptDO, PayRefundDO.receipt_id == PayReceiptDO.id)
            .join(PayAttemptDO, PayReceiptDO.attempt_id == PayAttemptDO.id)
            .join(PayOrderDO, PayAttemptDO.order_id == PayOrderDO.id)
            .where(
                PayRefundDO.id == identifier,
                PayOrderDO.member_id == member_id,
                PayRefundDO.app_id == PayOrderDO.app_id,
            )
            .execution_options(populate_existing=True)
        )
        return (await self.read_from_primary(stmt)).scalar_one_or_none()
