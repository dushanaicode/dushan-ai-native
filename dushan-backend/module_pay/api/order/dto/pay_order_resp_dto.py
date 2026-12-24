from pydantic import ConfigDict

from framework.common.schemas import BaseDTO
from module_pay.definitions.constants.pay_types import (
    AmountFen,
    AppCode,
    Currency,
    Identifier,
    RequestKey,
    UtcTime,
    Version,
)
from module_pay.definitions.enums.order_state_enum import OrderState


class PayOrderRespDTO(BaseDTO):
    model_config = ConfigDict(frozen=True)
    order_id: Identifier
    app_code: AppCode
    biz_no: RequestKey
    member_id: Identifier
    amount_fen: AmountFen
    currency: Currency
    state: OrderState
    version: Version
    expires_at: UtcTime
    paid_at: UtcTime | None
    closed_at: UtcTime | None
    has_applied_receipt: bool
    review_required: bool
