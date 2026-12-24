from typing import Literal

from pydantic import model_validator
from pydantic_core import PydanticCustomError

from framework.common.schemas import BaseRequestVO
from framework.common.validator import Email, Mobile, validate_field


class AuthRecoveryContactReqVO(BaseRequestVO):
    channel: Literal["sms", "email"] = "sms"
    mobile: str | None = None
    email: str | None = None

    @model_validator(mode="after")
    def validate_contact(self):
        if self.channel == "sms":
            if self.mobile is None or self.email is not None:
                raise PydanticCustomError(
                    "validation.system.mobile_recovery", "短信找回仅填写手机号"
                )
            validate_field(
                "validation.system.recovery_mobile",
                Mobile.require_mobile,
                field_name="mobile",
                value=self.mobile,
            )
        else:
            if self.email is None or self.mobile is not None:
                raise PydanticCustomError(
                    "validation.system.email_recovery", "邮箱找回仅填写邮箱地址"
                )
            validate_field(
                "validation.system.recovery_email",
                Email.require_email,
                field_name="email",
                value=self.email,
            )
        return self
