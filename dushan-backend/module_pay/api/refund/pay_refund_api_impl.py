from typing import override

from pydantic import validate_call

from framework.starter_di.public import Inject, service
from module_pay.api.refund.dto.pay_refund_resp_dto import PayRefundRespDTO
from module_pay.api.refund.pay_refund_api import PayRefundApi
from module_pay.definitions.constants.pay_types import (
    AmountFen,
    AppCode,
    Identifier,
    RequestKey,
    Version,
)
from module_pay.definitions.enums.refund_reason_enum import RefundReason
from module_pay.service.pay_refund_service import PayRefundService


@service(interface=PayRefundApi)
class PayRefundApiImpl(PayRefundApi):
    refunds: PayRefundService = Inject()

    @override
    @validate_call
    async def create_refund(
        self,
        app_code: AppCode,
        order_id: Identifier,
        biz_refund_no: RequestKey,
        amount_fen: AmountFen,
        reason_code: RefundReason,
        version: Version,
    ) -> PayRefundRespDTO:
        return await self.refunds.create(
            app_code, order_id, biz_refund_no, amount_fen, reason_code, version
        )

    @override
    @validate_call
    async def get_refund(self, app_code: AppCode, refund_id: Identifier) -> PayRefundRespDTO:
        return await self.refunds.get(app_code, refund_id)

    @override
    @validate_call
    async def get_by_business(
        self, app_code: AppCode, biz_refund_no: RequestKey
    ) -> PayRefundRespDTO | None:
        return await self.refunds.get_by_business(app_code, biz_refund_no)

    @override
    @validate_call
    async def retry_refund(
        self, app_code: AppCode, refund_id: Identifier, version: Version
    ) -> PayRefundRespDTO:
        return await self.refunds.retry(app_code, refund_id, version)
