from contextvars import ContextVar
from typing import Protocol, runtime_checkable

from module_pay.api.refund.dto.pay_refund_resp_dto import PayRefundRespDTO
from module_pay.controller.admin.demo_order.vo.pay_demo_order_refund_req_vo import (
    PayDemoOrderRefundReqVO,
)
from module_pay.dal.dataobject.pay_refund_do import PayRefundDO
from module_pay.definitions.constants.pay_types import AppCode
from module_pay.definitions.enums.refund_reason_enum import RefundReason


@runtime_checkable
class PayRefundService(Protocol):
    # 公开退款接口只传主单版本。示例业务的双版本前置条件只在本次调用生效。
    demo_request: ContextVar[PayDemoOrderRefundReqVO | None] = ContextVar(
        "pay_demo_refund", default=None
    )

    async def get(self, app_code: AppCode, refund_id: int) -> PayRefundRespDTO: ...

    async def get_by_business(
        self, app_code: AppCode, biz_refund_no: str
    ) -> PayRefundRespDTO | None: ...

    async def create(
        self,
        app_code: AppCode,
        order_id: int,
        biz_refund_no: str,
        amount_fen: int,
        reason_code: RefundReason,
        version: int,
    ) -> PayRefundRespDTO: ...

    async def retry(self, app_code: AppCode, refund_id: int, version: int) -> PayRefundRespDTO: ...

    async def sync(
        self, identifier: int, version: int | None, *, scheduled: PayRefundDO | None = None
    ) -> None: ...

    async def sweep(self) -> int: ...
