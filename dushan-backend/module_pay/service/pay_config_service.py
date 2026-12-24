from typing import Protocol, runtime_checkable

from module_pay.controller.admin.app.vo.pay_app_page_req_vo import PayAppPageReqVO
from module_pay.controller.admin.app.vo.pay_app_resp_vo import PayAppRespVO
from module_pay.controller.admin.app.vo.pay_app_update_req_vo import PayAppUpdateReqVO
from module_pay.controller.admin.app.vo.pay_status_req_vo import PayStatusReqVO
from module_pay.controller.admin.channel.vo.pay_channel_create_req_vo import PayChannelCreateReqVO
from module_pay.controller.admin.channel.vo.pay_channel_page_req_vo import PayChannelPageReqVO
from module_pay.controller.admin.channel.vo.pay_channel_page_resp_vo import PayChannelPageRespVO
from module_pay.controller.admin.channel.vo.pay_channel_resp_vo import PayChannelRespVO
from module_pay.controller.admin.channel.vo.pay_channel_update_req_vo import PayChannelUpdateReqVO
from module_pay.controller.app.order.vo.pay_page_resp_vo import PayPageRespVO


@runtime_checkable
class PayConfigService(Protocol):
    async def apps(self, req: PayAppPageReqVO) -> PayPageRespVO[PayAppRespVO]: ...

    async def app(self, identifier: int) -> PayAppRespVO: ...

    async def update_app(self, req: PayAppUpdateReqVO | PayStatusReqVO) -> PayAppRespVO: ...

    async def channels(self, req: PayChannelPageReqVO) -> PayChannelPageRespVO: ...

    async def channel(self, identifier: int) -> PayChannelRespVO: ...

    async def create_channel(self, req: PayChannelCreateReqVO) -> PayChannelRespVO: ...

    async def update_channel(
        self, req: PayChannelUpdateReqVO | PayStatusReqVO
    ) -> PayChannelRespVO: ...
