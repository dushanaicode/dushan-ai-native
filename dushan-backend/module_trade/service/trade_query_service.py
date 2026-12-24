from typing import Protocol, runtime_checkable

from module_trade.controller.vo.trade_req_vo import (
    AdminOrderPageReqVO,
    MemberOrderPageReqVO,
    RefundPageReqVO,
)
from module_trade.controller.vo.trade_resp_vo import (
    AdminOrderDetailRespVO,
    AdminOrderPageRespVO,
    MemberOrderDetailRespVO,
    MemberOrderPageRespVO,
    RefundDetailRespVO,
    RefundPageRespVO,
)


@runtime_checkable
class TradeQueryService(Protocol):
    def account(self, domain: str) -> int: ...

    async def admin(self, permissions: tuple[str, ...]) -> int: ...

    async def days(self, key: str) -> int: ...

    async def member_page(self, req: MemberOrderPageReqVO) -> MemberOrderPageRespVO: ...

    async def member_order(self, identifier: int) -> MemberOrderDetailRespVO: ...

    async def order_page(self, req: AdminOrderPageReqVO) -> AdminOrderPageRespVO: ...

    async def order(self, identifier: int) -> AdminOrderDetailRespVO: ...

    async def refund_page(self, req: RefundPageReqVO) -> RefundPageRespVO: ...

    async def refund(self, identifier: int) -> RefundDetailRespVO: ...
