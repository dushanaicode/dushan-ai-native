from abc import abstractmethod
from typing import Protocol, runtime_checkable

from module_pay.definitions.constants.pay_types import (
    AmountFen,
    AppCode,
    Currency,
    Identifier,
    RequestKey,
)
from module_pay.definitions.enums.refund_reason_enum import RefundReason
from module_pay.spi.notice.pay_event import PayEvent


@runtime_checkable
class PayNoticeHandler(Protocol):
    """每个应用唯一的业务消费方。加入支付侧同库写事务，不提交、不联网。"""

    app_code: AppCode

    @abstractmethod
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
        """只锁定和核对业务资格，核验失败抛出支付业务异常。"""
        ...

    @abstractmethod
    async def is_applied(self, event: PayEvent) -> bool:
        """锁定业务记录，核对该事件是否已经生效，不推进业务。"""
        ...

    @abstractmethod
    async def handle(self, event: PayEvent) -> None: ...
