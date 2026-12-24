from typing import Self

from pydantic import ConfigDict, Field, model_validator

from framework.common.contracts import SnowflakeIdStr
from framework.common.schemas import BaseVO
from module_pay.channel.contract import PaymentAction
from module_pay.definitions.constants.pay_types import UtcTime, Version
from module_pay.definitions.enums.action_enum import Action
from module_pay.definitions.enums.attempt_state_enum import AttemptState
from module_pay.definitions.enums.order_state_enum import OrderState
from module_pay.definitions.enums.product_enum import Product


class PaySubmitRespVO(BaseVO):
    model_config = ConfigDict(hide_input_in_errors=True)
    order_id: SnowflakeIdStr
    attempt_id: SnowflakeIdStr
    product: Product
    state: OrderState
    attempt_state: AttemptState
    version: Version
    expires_at: UtcTime
    action: Action
    payload: str | None = Field(repr=False)

    @model_validator(mode="after")
    def check_action(self) -> Self:
        if self.action != Action.NONE and (
            self.state != OrderState.OPEN or self.attempt_state != AttemptState.WAITING
        ):
            raise ValueError("pay.action.invalid")
        PaymentAction(
            product=self.product,
            attempt_id=int(self.attempt_id),
            action=self.action,
            payload=self.payload,
        )
        return self
