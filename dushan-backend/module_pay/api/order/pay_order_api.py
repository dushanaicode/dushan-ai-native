from typing import Protocol, runtime_checkable

from module_pay.api.order.dto.pay_order_resp_dto import PayOrderRespDTO
from module_pay.definitions.constants.pay_types import (
    AmountFen,
    AppCode,
    Currency,
    Identifier,
    RequestKey,
    Subject,
    Version,
)


@runtime_checkable
class PayOrderApi(Protocol):
    """由业务服务指定应用。建单加入业务事务，查询按应用和身份验证归属。"""

    async def lock_business(
        self, app_code: AppCode, biz_no: RequestKey
    ) -> PayOrderRespDTO | None: ...

    async def create_order(
        self,
        app_code: AppCode,
        biz_no: RequestKey,
        member_id: Identifier,
        subject: Subject,
        amount_fen: AmountFen,
        currency: Currency,
    ) -> PayOrderRespDTO: ...

    async def get_order(
        self, app_code: AppCode, order_id: Identifier, lock: bool
    ) -> PayOrderRespDTO: ...

    async def close_order(
        self, app_code: AppCode, order_id: Identifier, version: Version
    ) -> PayOrderRespDTO: ...
