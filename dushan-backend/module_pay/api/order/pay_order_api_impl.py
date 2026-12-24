from typing import override

from pydantic import ConfigDict, validate_call

from framework.starter_di.public import Inject, service
from module_pay.api.order.dto.pay_order_resp_dto import PayOrderRespDTO
from module_pay.api.order.pay_order_api import PayOrderApi
from module_pay.definitions.constants.pay_types import (
    AmountFen,
    AppCode,
    Currency,
    Identifier,
    RequestKey,
    Subject,
    Version,
)
from module_pay.service.pay_order_service import PayOrderService


@service(interface=PayOrderApi)
class PayOrderApiImpl(PayOrderApi):
    orders: PayOrderService = Inject()

    @override
    @validate_call
    async def lock_business(self, app_code: AppCode, biz_no: RequestKey) -> PayOrderRespDTO | None:
        return await self.orders.lock_business(app_code, biz_no)

    @override
    @validate_call
    async def create_order(
        self,
        app_code: AppCode,
        biz_no: RequestKey,
        member_id: Identifier,
        subject: Subject,
        amount_fen: AmountFen,
        currency: Currency,
    ) -> PayOrderRespDTO:
        return await self.orders.create(app_code, biz_no, member_id, subject, amount_fen, currency)

    @override
    @validate_call(config=ConfigDict(strict=True))
    async def get_order(
        self, app_code: AppCode, order_id: Identifier, lock: bool
    ) -> PayOrderRespDTO:
        return await self.orders.get_order(app_code, order_id, lock)

    @override
    @validate_call
    async def close_order(
        self, app_code: AppCode, order_id: Identifier, version: Version
    ) -> PayOrderRespDTO:
        return await self.orders.close_order(app_code, order_id, version)
