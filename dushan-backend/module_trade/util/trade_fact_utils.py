"""只比对原交易和日志，不查询现价或据此重复执行外部动作。"""

from framework.common.exception import ServiceException
from module_pay.api.order.dto.pay_order_resp_dto import PayOrderRespDTO
from module_pay.api.refund.dto.pay_refund_resp_dto import PayRefundRespDTO
from module_pay.spi.notice.pay_event import PayEvent
from module_trade.controller.vo.trade_req_vo import ApplyRefundReqVO, CreateOrderReqVO
from module_trade.dal.dataobject.trade_order_do import TradeOrderDO
from module_trade.dal.dataobject.trade_order_log_do import TradeOrderLogDO
from module_trade.dal.dataobject.trade_refund_do import TradeRefundDO
from module_trade.definitions.constants.error_code_constants import ErrorCodeConstants as Errors


def check_purchase(order: TradeOrderDO, req: CreateOrderReqVO) -> None:
    receiver = req.receiver
    if (
        order.order_no != req.request_key
        or order.spu_id != int(req.spu_id)
        or order.sku_id != int(req.sku_id)
        or order.spu_version != req.spu_version
        or order.quantity != req.quantity
        or order.unit_price_fen != req.expected_unit_price_fen
        or order.fulfillment_type != req.fulfillment_type
        or order.delivery_target != req.delivery_target
        or order.receiver_name != (receiver.name if receiver is not None else None)
        or order.receiver_mobile != (receiver.mobile if receiver is not None else None)
        or order.receiver_address != (receiver.full_address if receiver is not None else None)
    ):
        raise ServiceException(Errors.KEY_CONFLICT)


def check_application(
    order: TradeOrderDO, row: TradeRefundDO, log: TradeOrderLogDO, req: ApplyRefundReqVO
) -> None:
    if log.actor_id != order.member_id:
        raise ServiceException(Errors.NOT_FOUND)
    if (log.action, log.actor_type, log.order_id, log.refund_id) != (
        "APPLY",
        "MEMBER",
        row.order_id,
        row.id,
    ):
        raise ServiceException(Errors.FACT_MISMATCH)
    # APPLY 同时推进订单版本，原提交版本可从该申请唯一的发起记录还原。
    if (row.order_id, row.biz_refund_no, row.request_reason, log.order_version) != (
        order.id,
        req.apply_key,
        req.reason,
        req.version + 1,
    ):
        raise ServiceException(Errors.KEY_CONFLICT)


def approval_matches(order: TradeOrderDO, row: TradeRefundDO, log: TradeOrderLogDO) -> bool:
    # 批准后冻结履约，产生新的业务版本前只能核对该次审批。
    return (
        row.order_id == order.id
        and row.amount_fen == order.amount_fen
        and log.action == "APPROVE"
        and log.actor_type == "ADMIN"
        and log.actor_id == row.reviewer_id
        and log.order_id == order.id
        and log.order_version == order.version
        and log.refund_id == row.id
        and log.from_state == log.to_state == order.state
        and log.reason == row.evidence_ref
        and (order.state == "TO_FULFILL") == (row.evidence_ref is None)
    )


def check_event(
    order: TradeOrderDO, event: PayEvent, refund: TradeRefundDO | None, log: TradeOrderLogDO | None
) -> None:
    """核对原单、原额、业务时间和已有日志的归属。"""
    if (
        event.app_code,
        event.biz_no,
        event.order_id,
        event.member_id,
        event.amount_fen,
        event.currency,
    ) != (
        "TRADE",
        order.order_no,
        order.pay_order_id,
        order.member_id,
        order.amount_fen,
        order.currency,
    ):
        raise ServiceException(Errors.FACT_MISMATCH)
    if event.type == "REFUNDED" and (
        refund is None
        or refund.order_id != order.id
        or refund.biz_refund_no != event.biz_refund_no
        or refund.amount_fen != event.amount_fen
        or refund.pay_refund_id not in (None, event.refund_id)
    ):
        raise ServiceException(Errors.FACT_MISMATCH)
    if log is None:
        return
    if (
        log.actor_type != "PAY_NOTICE"
        or log.order_id != order.id
        or log.event_no != event.event_no
        or log.action != event.type
        or log.occurred_at != event.occurred_at
        or log.order_version > order.version
    ):
        raise ServiceException(Errors.FACT_MISMATCH)
    if event.type == "PAID":
        if order.paid_at != event.occurred_at or log.refund_id is not None:
            raise ServiceException(Errors.FACT_MISMATCH)
    elif (
        order.state != "REFUNDED"
        or log.order_version != order.version
        or refund.state != "SUCCESS"
        or log.refund_id != refund.id
        or refund.pay_refund_id != event.refund_id
        or refund.refunded_at != event.occurred_at
    ):
        raise ServiceException(Errors.FACT_MISMATCH)


def check_payment(order: TradeOrderDO, payment: PayOrderRespDTO) -> None:
    if (
        payment.app_code,
        payment.order_id,
        payment.biz_no,
        payment.member_id,
        payment.amount_fen,
        payment.currency,
        payment.expires_at,
    ) != (
        "TRADE",
        order.pay_order_id,
        order.order_no,
        order.member_id,
        order.amount_fen,
        order.currency,
        order.expires_at,
    ):
        raise ServiceException(Errors.FACT_MISMATCH)


def check_refund(order: TradeOrderDO, row: TradeRefundDO, payment: PayRefundRespDTO) -> None:
    if (
        (
            payment.order_id,
            payment.biz_refund_no,
            payment.amount_fen,
            payment.currency,
            payment.reason_code,
        )
        != (order.pay_order_id, row.biz_refund_no, row.amount_fen, order.currency, row.reason_code)
        or row.order_id != order.id
        or row.amount_fen != order.amount_fen
    ):
        raise ServiceException(Errors.FACT_MISMATCH)
    if row.state == "SUCCESS" and (payment.state, payment.id, payment.refunded_at) != (
        "SUCCESS",
        row.pay_refund_id,
        row.refunded_at,
    ):
        raise ServiceException(Errors.FACT_MISMATCH)
