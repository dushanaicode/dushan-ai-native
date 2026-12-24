from typing import Annotated, Any

from pydantic import Field, field_validator

from framework.common.schemas import BaseRequestVO
from framework.common.validator import InEnum, NotEmpty, validate_field
from module_system.definitions.enums.social.social_type_enum import SocialTypeEnum


class AppAuthSocialAuthRedirectReqVO(BaseRequestVO):
    """用户 App - 社交授权跳转 Request VO。"""

    type: Annotated[int, Field(..., description="社交平台类型，参见 SocialTypeEnum 枚举值")]
    redirect_uri: Annotated[str, Field(..., description="前端回调重定向 URI")]

    @field_validator("type", mode="after")
    @classmethod
    def _validate_type(cls, v: int) -> int:
        validate_field(
            "validation.member.social_type_range",
            InEnum.require_in_enum,
            "type",
            v,
            SocialTypeEnum,
            "社交平台类型不在允许范围内",
        )
        return v

    @field_validator("redirect_uri", mode="before")
    @classmethod
    def _validate_redirect_uri(cls, v: Any) -> Any:
        validate_field(
            "validation.member.redirect_required",
            NotEmpty.require_not_empty,
            field_name="redirect_uri",
            value=v,
            error_msg="重定向地址不能为空",
        )
        return v
