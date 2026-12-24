from framework.common.exception import ServiceException
from framework.starter_di.public import Inject, service
from module_pay.definitions.constants.error_code_constants import ErrorCodeConstants as Errors
from module_pay.service.pay_ledger_service import PayLedgerService
from module_pay.spi.notice.pay_event import PayEvent
from module_pay.spi.notice.pay_notice_handler import PayNoticeHandler


@service(providers=[PayNoticeHandler])
class TradeConsumer(PayNoticeHandler):
    """支付测试专用。用已批准的七项事实和已消费事件模拟业务侧。"""

    app_code = "TRADE"
    ledger: PayLedgerService = Inject()

    def __init__(self):
        self.approved = None
        self.checks = []
        self.applied = {}
        self.probes = []

    async def verify_refund_approval(
        self, order_id, biz_no, member_id, biz_refund_no, amount_fen, currency, reason_code
    ):
        assert self.ledger.db.in_transaction()
        actual = (order_id, biz_no, member_id, biz_refund_no, amount_fen, currency, reason_code)
        self.checks.append(actual)
        if self.approved is None:
            raise ServiceException(Errors.NOT_REFUNDABLE)
        if self.approved != actual:
            raise ServiceException(Errors.FACT_MISMATCH)

    async def is_applied(self, event: PayEvent) -> bool:
        assert self.ledger.db.in_transaction() and event.app_code == self.app_code
        self.probes.append(event.event_no)
        if event.event_no not in self.applied:
            return False
        if self.applied[event.event_no] != event:
            raise ServiceException(Errors.FACT_MISMATCH)
        return True

    async def handle(self, event: PayEvent) -> None:
        self.ledger.workload("pay.notice.dispatch")
        assert self.ledger.db.in_transaction() and event.app_code == self.app_code
        assert event.event_no not in self.applied
        if event.type == "REFUNDED":
            assert any(
                e.order_id == event.order_id and e.type == "PAID" for e in self.applied.values()
            )
            assert self.approved[3] == event.biz_refund_no
        self.applied[event.event_no] = event
