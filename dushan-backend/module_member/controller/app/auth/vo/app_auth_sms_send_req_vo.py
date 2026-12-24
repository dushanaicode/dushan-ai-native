from typing import Annotated, Any, ClassVar

from pydantic import Field, field_validator
from pydantic_core import PydanticCustomError

from framework.common.validator import InEnum, Mobile, NotEmpty, NotNull, validate_field
from module_member.controller.app.auth.vo.app_auth_captcha_req_vo import AppAuthCaptchaReqVO
from module_system.definitions.enums.sms.sms_scene_enum import SmsSceneEnum


class AppAuthSmsSendReqVO(AppAuthCaptchaReqVO):
    """用户 App - 匿名发送手机验证码 Request VO，仅允许会员登录与忘记密码场景。"""

    ANONYMOUS_SCENES: ClassVar[frozenset[int]] = frozenset(
        {
            SmsSceneEnum.MEMBER_LOGIN.code,
            SmsSceneEnum.MEMBER_RESET_PASSWORD.code,
        }
    )

    mobile: Annotated[str, Field(..., description="手机号码")]
    scene: Annotated[int, Field(..., description="短信场景")]
    model_config = {
        "json_schema_extra": {
            "examples": [
                {
                    "mobile": "13312341234",
                    "scene": 1,
                    "verification": "sample-captcha-verification-token",
                }
            ]
        }
    }

    @field_validator("mobile", mode="before")
    @classmethod
    def _validate_mobile(cls, v: Any) -> Any:
        validate_field(
            "validation.member.mobile_required",
            NotEmpty.require_not_empty,
            field_name="mobile",
            value=v,
            error_msg="手机号不能为空",
        )
        validate_field(
            "validation.member.invalid_mobile",
            Mobile.require_mobile,
            field_name="mobile",
            value=v,
            error_msg="手机号格式不正确",
        )
        return v

    @field_validator("scene", mode="before")
    @classmethod
    def _validate_scene(cls, v: Any) -> Any:
        validate_field(
            "validation.member.sms_scene_required",
            NotNull.require_not_null,
            field_name="scene",
            value=v,
            error_msg="发送场景不能为空",
        )
        validate_field(
            "validation.member.invalid_sms_scene",
            InEnum.require_in_enum,
            field_name="scene",
            value=v,
            enum_class=SmsSceneEnum,
            error_msg="短信场景必须在指定范围 {values}",
        )
        if v not in cls.ANONYMOUS_SCENES:
            raise PydanticCustomError(
                "validation.member.public_sms_scene", "公开入口仅允许会员登录或忘记密码短信场景"
            )
        return v
