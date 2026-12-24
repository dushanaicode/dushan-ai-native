from typing import Annotated, Any

from pydantic import Field, field_validator

from framework.common.validator import Mobile, NotEmpty, validate_field
from module_system.controller.admin.auth.vo.auth.captcha_verification_req_vo import (
    CaptchaVerificationReqVO,
)


class AuthSmsLoginReqVO(CaptchaVerificationReqVO):
    """管理后台 - 短信验证码登录 Request VO"""

    mobile: Annotated[str, Field(..., description="手机号")]
    code: Annotated[str, Field(..., description="短信验证码")]
    model_config = {
        "json_schema_extra": {
            "examples": [
                {
                    "mobile": "13312341234",
                    "code": "123456",
                    "captchaVerification": "PfcH6mgr8tpXuMWFjvW6YVaqrswIuwmWI5dsVZSg7sGpWtDCUbHuDEXl3cFB1+VvCC/rAkSwK8Fad52FSuncVg==",
                }
            ]
        }
    }

    @field_validator("mobile", mode="before")
    @classmethod
    def _validate_mobile(cls, v: Any) -> Any:
        validate_field(
            "validation.system.mobile_required",
            NotEmpty.require_not_empty,
            field_name="mobile",
            value=v,
            error_msg="手机号不能为空",
        )
        validate_field(
            "validation.system.mobile_invalid",
            Mobile.require_mobile,
            field_name="mobile",
            value=v,
            error_msg="手机号格式不正确",
        )
        return v

    @field_validator("code", mode="before")
    @classmethod
    def _validate_code(cls, v: Any) -> Any:
        validate_field(
            "validation.system.sms_code_required",
            NotEmpty.require_not_empty,
            field_name="code",
            value=v,
            error_msg="手机短信验证码不能为空",
        )
        return v
