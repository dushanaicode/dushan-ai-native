from typing import Any

from pydantic import Field, field_validator

from framework.common.schemas import BaseRequestVO
from framework.common.validator import NotEmpty, validate_field


class AppAuthCaptchaReqVO(BaseRequestVO):
    """用户 App - 行为验证码 Request VO。"""

    verification: str | None = Field(None, description="行为验证码凭证，验证码开启时需传递")
    model_config = {
        "json_schema_extra": {"examples": [{"verification": "sample-captcha-verification-token"}]}
    }

    @field_validator("verification", mode="before")
    @classmethod
    def _validate_verification(cls, v: Any) -> Any:
        if v is not None:
            validate_field(
                "validation.member.captcha_required",
                NotEmpty.require_not_empty,
                field_name="verification",
                value=v,
                error_msg="验证码不能为空",
            )
        return v
