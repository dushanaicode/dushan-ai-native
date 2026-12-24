from typing import Protocol, runtime_checkable

from module_trade.controller.vo.trade_req_vo import (
    ApplyRefundReqVO,
    CancelOrderReqVO,
    CreateOrderReqVO,
    OrderActionReqVO,
    ResumeRefundReqVO,
    ReviewRefundReqVO,
)
from module_trade.controller.vo.trade_resp_vo import (
    AdminOrderDetailRespVO,
    ApplyRefundRespVO,
    CreateOrderRespVO,
    MemberOrderDetailRespVO,
    RefundDetailRespVO,
)


@runtime_checkable
class TradeCommandService(Protocol):
    async def create(self, req: CreateOrderReqVO) -> CreateOrderRespVO: ...

    async def fulfill(self, req: OrderActionReqVO) -> tuple[AdminOrderDetailRespVO, bool]: ...

    async def cancel(self, req: CancelOrderReqVO) -> AdminOrderDetailRespVO: ...

    async def member_cancel(self, req: CancelOrderReqVO) -> MemberOrderDetailRespVO: ...

    async def receive(self, req: OrderActionReqVO) -> MemberOrderDetailRespVO: ...

    async def apply(self, req: ApplyRefundReqVO) -> ApplyRefundRespVO: ...

    async def review(self, req: ReviewRefundReqVO) -> RefundDetailRespVO: ...

    async def payout(self, req: ResumeRefundReqVO) -> RefundDetailRespVO: ...

    async def sweep(self, capability: str) -> tuple[int, list[int]]: ...
