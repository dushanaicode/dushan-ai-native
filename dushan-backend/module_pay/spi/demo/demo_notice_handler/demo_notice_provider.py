from typing import override

from framework.common.exception import ServiceException
from framework.starter_di.public import Inject, service
from module_pay.definitions.constants.error_code_constants import ErrorCodeConstants as Errors
from module_pay.definitions.constants.pay_types import AmountFen, Currency, Identifier, RequestKey
from module_pay.definitions.enums.event_type_enum import EventType
from module_pay.definitions.enums.refund_reason_enum import RefundReason
from module_pay.service.pay_ledger_service import PayLedgerService
from module_pay.service.pay_refund_service import PayRefundService
from module_pay.spi.notice.pay_event import PayEvent
from module_pay.spi.notice.pay_notice_handler import PayNoticeHandler


@service(providers=[PayNoticeHandler])
class DemoNoticeHandler(PayNoticeHandler):
    app_code = "DEMO"
    ledger: PayLedgerService = Inject()

    @override
    async def verify_refund_approval(
        self,
        order_id: Identifier,
        biz_no: RequestKey,
        member_id: Identifier,
        biz_refund_no: RequestKey,
        amount_fen: AmountFen,
        currency: Currency,
        reason_code: RefundReason,
    ) -> None:
        ledger = self.ledger
        order = await ledger.order(order_id, lock=True)
        demo = ledger.require(await ledger.demos.by_order(order_id, lock=True))
        ledger.check_demo(order, demo)
        if (order.biz_no, order.member_id, order.amount_fen, order.currency) != (
            biz_no,
            member_id,
            amount_fen,
            currency,
        ):
            raise ServiceException(Errors.FACT_MISMATCH)
        req = PayRefundService.demo_request.get()
        if req is not None:
            if (demo.id, biz_refund_no, reason_code) != (
                req.id,
                req.biz_refund_no,
                req.reason_code,
            ):
                raise ServiceException(Errors.DEMO_CONFLICT)
            ledger.version(demo.version, req.version)
        if not demo.paid or demo.refunded:
            raise ServiceException(Errors.NOT_REFUNDABLE)

    @override
    async def is_applied(self, event: PayEvent) -> bool:
        ledger = self.ledger
        if event.app_code != self.app_code:
            raise ServiceException(Errors.DEMO_CONFLICT)
        order = await ledger.order(event.order_id, lock=True)
        demo = ledger.require(await ledger.demos.by_order(order.id, lock=True))
        ledger.check_demo(order, demo)
        if (event.biz_no, event.member_id, event.amount_fen, event.currency) != (
            order.biz_no,
            order.member_id,
            order.amount_fen,
            order.currency,
        ) or (demo.refunded and not demo.paid):
            raise ServiceException(Errors.DEMO_CONFLICT)
        if event.type == EventType.PAID:
            if event.occurred_at != order.paid_at:
                raise ServiceException(Errors.DEMO_CONFLICT)
            return demo.paid
        if not demo.paid:
            raise ServiceException(Errors.DEMO_CONFLICT)
        return demo.refunded

    @override
    async def handle(self, event: PayEvent) -> None:
        ledger = self.ledger
        ledger.workload("pay.notice.dispatch")
        # 派发方已按固定顺序锁定主单、示例、通知和日志，当前处理只加入该事务。
        if not ledger.db.in_transaction() or event.app_code != self.app_code:
            raise ServiceException(Errors.DEMO_CONFLICT)
        demo = ledger.require(await ledger.demos.by_order(event.order_id, lock=True))
        notice = ledger.require(await ledger.notices.by_event(event.event_no, lock=True))
        if (demo.member_id, demo.amount_fen) != (event.member_id, event.amount_fen) or (
            notice.order_id,
            notice.event_type,
            notice.refund_id,
        ) != (event.order_id, event.type, event.refund_id):
            raise ServiceException(Errors.DEMO_CONFLICT)
        if notice.state == "DONE":
            return
        if notice.state != "RUNNING" or notice.lease_until <= ledger.now():
            raise ServiceException(Errors.NOTICE_RETRY_DENIED)
        if event.type == EventType.PAID:
            changed = await ledger.demos.mark_paid(event.order_id, demo.version)
        else:
            paid = await ledger.notices.by_order_event(event.order_id, EventType.PAID)
            if paid is None or paid.state != "DONE":
                raise ServiceException(Errors.DEMO_CONFLICT)
            changed = await ledger.demos.mark_refunded(event.order_id, demo.version)
        if not changed:
            ledger.require(await ledger.demos.by_order(event.order_id, lock=True))
            raise ServiceException(Errors.DEMO_CONFLICT)
