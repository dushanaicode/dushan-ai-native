from typing import override

from framework.common.exception import ServiceException
from framework.starter_di.public import Inject, service
from framework.starter_security.public import SecurityContext, SecurityErrorCodes, SecurityException
from module_pay.definitions.constants.error_code_constants import ErrorCodeConstants as PayErrors
from module_pay.definitions.constants.pay_types import AmountFen, Currency, Identifier, RequestKey
from module_pay.definitions.enums.refund_reason_enum import RefundReason
from module_pay.spi.notice.pay_event import PayEvent
from module_pay.spi.notice.pay_notice_handler import PayNoticeHandler
from module_product.api.stock.product_stock_api import ProductStockApi
from module_trade.dal.dataobject.trade_order_do import TradeOrderDO
from module_trade.dal.dataobject.trade_refund_do import TradeRefundDO
from module_trade.dal.mapper.trade_order_log_mapper import TradeOrderLogMapper
from module_trade.dal.mapper.trade_order_mapper import TradeOrderMapper
from module_trade.dal.mapper.trade_refund_mapper import TradeRefundMapper
from module_trade.service.bo.trade_state_bo import Operator, notice_step, verify_refund_approval
from module_trade.util.trade_fact_utils import approval_matches, check_event
from module_trade.util.trade_transition_utils import advance, changed


@service(providers=[PayNoticeHandler])
class TradeNoticeProvider(PayNoticeHandler):
    """支付已锁定实收及原退款。本消费者只加入该事务，不反向调用支付服务。"""

    app_code = "TRADE"
    orders: TradeOrderMapper = Inject()
    refunds: TradeRefundMapper = Inject()
    logs: TradeOrderLogMapper = Inject()
    stock: ProductStockApi = Inject()
    security: SecurityContext = Inject()

    async def _order(self, order_id: int) -> TradeOrderDO:
        order = await self.orders.lock(order_id)
        if order is None:
            raise ServiceException(PayErrors.FACT_MISMATCH)
        return order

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
        order = await self._order(order_id)
        refund = await self.refunds.latest(order.id)
        approval = (
            await self.logs.action(order.id, "APPROVE", refund.id) if refund is not None else None
        )
        verify_refund_approval(
            order_id,
            biz_no,
            member_id,
            biz_refund_no,
            amount_fen,
            currency,
            reason_code,
            order=order,
            refund=refund,
            approval=approval,
        )

    async def _facts(self, event: PayEvent) -> tuple[TradeOrderDO, TradeRefundDO | None]:
        order = await self._order(event.order_id)
        refund = await self.refunds.latest(order.id) if event.type == "REFUNDED" else None
        return order, refund

    @override
    async def is_applied(self, event: PayEvent) -> bool:
        # 此处也供员工核对使用。退款先到时由派发方等待 PAID 通知 DONE。
        order, refund = await self._facts(event)
        previous = await self.logs.by_event(event.event_no)
        try:
            if previous is None:
                check_event(order, event, refund, None)
                return False
            notice_step(
                order,
                event,
                Operator("PAY_NOTICE", None, frozenset(), "pay.notice.dispatch"),
                refund,
                paid_notice_done=order.paid_at is not None,
                previous=previous,
            )
            return True
        except ServiceException as exc:
            raise ServiceException(PayErrors.FACT_MISMATCH) from exc

    @override
    async def handle(self, event: PayEvent) -> None:
        workload = self.security.current_workload()
        if (
            workload is None
            or workload.audience != "module_pay"
            or workload.capabilities != {"pay.notice.dispatch"}
        ):
            raise SecurityException(SecurityErrorCodes.DENIED)
        actor = Operator("PAY_NOTICE", None, frozenset(), "pay.notice.dispatch")
        order, refund = await self._facts(event)
        previous = await self.logs.by_event(event.event_no)
        paid = await self.logs.action(order.id, "PAID") if event.type == "REFUNDED" else None
        try:
            transition = notice_step(
                order,
                event,
                actor,
                refund,
                previous=previous,
                paid_notice_done=paid is not None and paid.occurred_at == order.paid_at,
            )
        except ServiceException as exc:
            raise ServiceException(PayErrors.FACT_MISMATCH) from exc
        if transition is None:
            return
        step, result = transition
        at = event.occurred_at
        if event.type == "PAID":
            await advance(
                self.orders,
                self.logs,
                order,
                actor,
                event.type,
                step.state,
                at,
                event_no=event.event_no,
                paid_at=at,
                next_check_at=None,
            )
            return
        approval = await self.logs.action(order.id, "APPROVE", refund.id)
        if approval is None or not approval_matches(order, refund, approval):
            raise ServiceException(PayErrors.FACT_MISMATCH)
        changed(
            await self.refunds.change(refund, result, pay_refund_id=event.refund_id, refunded_at=at)
        )
        await advance(
            self.orders,
            self.logs,
            order,
            actor,
            event.type,
            step.state,
            at,
            event_no=event.event_no,
            refund_id=refund.id,
            next_check_at=None,
        )
        if step.stock == "release":
            await self.stock.release(order.spu_id, order.sku_id, order.quantity)
