from typing import Annotated, Any, ClassVar

from pydantic import Field, field_validator
from pydantic_core import PydanticCustomError

from framework.common.schemas import BaseRequestVO
from framework.common.validator import InEnum, Mobile, NotEmpty, NotNull, validate_field
from module_system.definitions.enums.sms.sms_scene_enum import SmsSceneEnum


class AppAuthMemberSmsSendReqVO(BaseRequestVO):
    """用户 App - 已登录会员发送手机验证码 Request VO，仅允许修改手机、修改密码与注销账号场景。"""

    AUTHENTICATED_SCENES: ClassVar[frozenset[int]] = frozenset(
        {
            SmsSceneEnum.MEMBER_UPDATE_MOBILE.code,
            SmsSceneEnum.MEMBER_UPDATE_PASSWORD.code,
            SmsSceneEnum.MEMBER_DELETE_ACCOUNT.code,
        }
    )

    mobile: Annotated[
        str | None, Field(None, description="目标手机号；留空时发送至当前会员绑定手机")
    ]
    scene: Annotated[int, Field(..., description="短信场景")]
    model_config = {
        "json_schema_extra": {
            "examples": [
                {
                    "mobile": "13312341234",
                    "scene": 2,
                }
            ]
        }
    }

    @field_validator("mobile", mode="before")
    @classmethod
    def _validate_mobile(cls, v: Any) -> Any:
        if v is None:
            return v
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
        if v not in cls.AUTHENTICATED_SCENES:
            raise PydanticCustomError(
                "validation.member.member_sms_scene",
                "已登录入口仅允许修改手机、修改密码或注销账号短信场景",
            )
        return v
