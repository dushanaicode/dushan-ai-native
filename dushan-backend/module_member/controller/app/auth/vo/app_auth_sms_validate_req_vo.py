from typing import Annotated, Any, ClassVar

from pydantic import Field, field_validator
from pydantic_core import PydanticCustomError

from framework.common.schemas import BaseRequestVO
from framework.common.validator import InEnum, Mobile, NotEmpty, NotNull, validate_field
from module_member.controller.app.auth.vo.app_auth_sms_send_req_vo import AppAuthSmsSendReqVO
from module_system.definitions.enums.sms.sms_scene_enum import SmsSceneEnum


class AppAuthSmsValidateReqVO(BaseRequestVO):
    """用户 App - 公开预校验手机验证码 Request VO（仅校验不消费，仅允许匿名场景）。"""

    ANONYMOUS_SCENES: ClassVar[frozenset[int]] = AppAuthSmsSendReqVO.ANONYMOUS_SCENES

    mobile: Annotated[str, Field(..., description="手机号码")]
    code: Annotated[str, Field(..., description="短信验证码")]
    scene: Annotated[int, Field(..., description="短信场景")]
    model_config = {
        "json_schema_extra": {
            "examples": [
                {
                    "mobile": "13312341234",
                    "code": "1234",
                    "scene": 1,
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

    @field_validator("code", mode="before")
    @classmethod
    def _validate_code(cls, v: Any) -> Any:
        validate_field(
            "validation.member.sms_code_required",
            NotEmpty.require_not_empty,
            field_name="code",
            value=v,
            error_msg="手机短信验证码不能为空",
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
                "validation.member.public_validation_scene",
                "公开预校验入口仅允许会员登录或忘记密码短信场景",
            )
        return v
