"""只在已锁定原订单的写事务内变更交易与时间线。"""

from datetime import UTC, datetime

from framework.common.exception import ServiceException
from module_trade.dal.dataobject.trade_order_do import TradeOrderDO
from module_trade.dal.dataobject.trade_order_log_do import TradeOrderLogDO
from module_trade.dal.mapper.trade_order_log_mapper import TradeOrderLogMapper
from module_trade.dal.mapper.trade_order_mapper import TradeOrderMapper
from module_trade.definitions.constants.error_code_constants import ErrorCodeConstants as Errors
from module_trade.service.bo.trade_state_bo import Operator


def now_utc() -> datetime:
    return datetime.now(UTC).replace(tzinfo=None, microsecond=0)


def changed(count: int) -> None:
    if count != 1:
        raise ServiceException(Errors.VERSION_CONFLICT)


async def advance(
    orders: TradeOrderMapper,
    logs: TradeOrderLogMapper,
    order: TradeOrderDO,
    operator: Operator,
    action: str,
    target: str,
    occurred_at: datetime,
    *,
    refund_id: int | None = None,
    reason: str | None = None,
    event_no: str | None = None,
    **values: object,
) -> None:
    # 在 ORM 同步会话前保留原状态，申请变更也独占一个订单版本。
    log = TradeOrderLogDO(
        order_id=order.id,
        order_version=order.version + 1,
        from_state=order.state,
        to_state=target,
        actor_type=operator.actor,
        actor_id=operator.identifier,
        action=action,
        occurred_at=occurred_at,
        reason=reason,
        refund_id=refund_id,
        event_no=event_no,
    )
    changed(await orders.change(order, state=target, version=log.order_version, **values))
    await logs.insert(log)
