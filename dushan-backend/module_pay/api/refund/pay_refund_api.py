from typing import Protocol, runtime_checkable

from module_pay.api.refund.dto.pay_refund_resp_dto import PayRefundRespDTO
from module_pay.definitions.constants.pay_types import (
    AmountFen,
    AppCode,
    Identifier,
    RequestKey,
    Version,
)
from module_pay.definitions.enums.refund_reason_enum import RefundReason


@runtime_checkable
class PayRefundApi(Protocol):
    """退款服务持有短事务。先比对原键，再校验新请求的主单版本，提交后才外调。"""

    async def create_refund(
        self,
        app_code: AppCode,
        order_id: Identifier,
        biz_refund_no: RequestKey,
        amount_fen: AmountFen,
        reason_code: RefundReason,
        version: Version,
    ) -> PayRefundRespDTO: ...

    async def get_refund(self, app_code: AppCode, refund_id: Identifier) -> PayRefundRespDTO: ...

    async def get_by_business(
        self, app_code: AppCode, biz_refund_no: RequestKey
    ) -> PayRefundRespDTO | None: ...

    async def retry_refund(
        self, app_code: AppCode, refund_id: Identifier, version: Version
    ) -> PayRefundRespDTO: ...
