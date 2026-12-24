from typing import Annotated

from fastapi import APIRouter, Depends, Path, Request, Response
from fastapi.responses import JSONResponse, PlainTextResponse

from framework.starter_di.public import DiDependency
from framework.starter_web.public import AccessLogPolicy, RoutePolicy
from module_pay.controller.admin.notify.notify_handler import NotifyHandler
from module_pay.definitions.enums.product_enum import Product

notify_router = APIRouter(prefix="/admin-api/pay/notify", tags=["Pay - 支付回调"])
_NO_STORE = {"Cache-Control": "no-store"}


class NotifyController:
    @staticmethod
    def _wechat(status: int) -> Response:
        if status == 204:
            return Response(status_code=204, headers=_NO_STORE)
        return JSONResponse({"code": "FAIL"}, status_code=status, headers=_NO_STORE)

    @staticmethod
    @notify_router.post(
        "/wechat/{channelId}/payment",
        summary="微信支付通知",
        status_code=204,
        response_class=Response,
    )
    @RoutePolicy.public()
    @AccessLogPolicy(enabled=False)
    async def wechat_payment(
        request: Request,
        channel_id: Annotated[str, Path(alias="channelId")],
        handler: NotifyHandler = Depends(DiDependency(NotifyHandler)),
    ) -> Response:
        return NotifyController._wechat(
            await handler.receive(request, channel_id, Product.WX_NATIVE, "PAYMENT")
        )

    @staticmethod
    @notify_router.post(
        "/wechat/{channelId}/refund",
        summary="微信退款通知",
        status_code=204,
        response_class=Response,
    )
    @RoutePolicy.public()
    @AccessLogPolicy(enabled=False)
    async def wechat_refund(
        request: Request,
        channel_id: Annotated[str, Path(alias="channelId")],
        handler: NotifyHandler = Depends(DiDependency(NotifyHandler)),
    ) -> Response:
        return NotifyController._wechat(
            await handler.receive(request, channel_id, Product.WX_NATIVE, "REFUND")
        )

    @staticmethod
    @notify_router.post(
        "/alipay/{channelId}", summary="支付宝支付通知", response_class=PlainTextResponse
    )
    @RoutePolicy.public()
    @AccessLogPolicy(enabled=False)
    async def alipay(
        request: Request,
        channel_id: Annotated[str, Path(alias="channelId")],
        handler: NotifyHandler = Depends(DiDependency(NotifyHandler)),
    ) -> Response:
        status = await handler.receive(request, channel_id, Product.ALI_PC, "PAYMENT")
        return PlainTextResponse("success" if status == 204 else "failure", headers=_NO_STORE)
