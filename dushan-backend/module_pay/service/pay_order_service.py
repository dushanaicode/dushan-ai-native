from typing import Protocol, runtime_checkable

from module_pay.api.order.dto.pay_order_resp_dto import PayOrderRespDTO
from module_pay.controller.admin.demo_order.vo.pay_demo_order_mock_pay_req_vo import (
    PayDemoOrderMockPayReqVO,
)
from module_pay.controller.admin.order.vo.mock_pay_req_vo import MockPayReqVO
from module_pay.controller.app.order.vo.pay_submit_req_vo import PaySubmitReqVO
from module_pay.controller.app.order.vo.pay_submit_resp_vo import PaySubmitRespVO
from module_pay.controller.app.order.vo.pay_version_req_vo import PayVersionReqVO
from module_pay.dal.dataobject.pay_channel_do import PayChannelDO
from module_pay.dal.dataobject.pay_order_do import PayOrderDO
from module_pay.definitions.constants.pay_types import AppCode


@runtime_checkable
class PayOrderService(Protocol):
    async def lock_business(self, app_code: AppCode, biz_no: str) -> PayOrderRespDTO | None: ...

    async def create(
        self,
        app_code: AppCode,
        biz_no: str,
        member_id: int,
        subject: str,
        amount_fen: int,
        currency: str,
    ) -> PayOrderRespDTO: ...

    async def get_order(self, app_code: AppCode, order_id: int, lock: bool) -> PayOrderRespDTO: ...

    async def close_order(
        self, app_code: AppCode, order_id: int, version: int
    ) -> PayOrderRespDTO: ...

    async def mock_pay(self, req: MockPayReqVO | PayDemoOrderMockPayReqVO) -> None: ...

    def eligible(self, order: PayOrderDO, channel: PayChannelDO) -> bool: ...

    async def submit(self, req: PaySubmitReqVO) -> PaySubmitRespVO: ...

    async def sync(self, req: PayVersionReqVO, *, member: bool, close: bool) -> None: ...

    async def sweep(self) -> int: ...
