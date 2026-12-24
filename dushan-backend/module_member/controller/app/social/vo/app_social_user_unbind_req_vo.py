from typing import Annotated, Any

from pydantic import Field, field_validator

from framework.common.schemas import BaseRequestVO
from framework.common.validator import InEnum, NotEmpty, validate_field
from module_system.definitions.enums.social.social_type_enum import SocialTypeEnum


class AppSocialUserUnbindReqVO(BaseRequestVO):
    """用户 App - 取消社交绑定 Request VO。"""

    type: Annotated[int, Field(..., description="社交平台类型，参见 SocialTypeEnum")]
    openid: Annotated[str, Field(..., description="社交用户的 openid")]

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

    @field_validator("openid", mode="before")
    @classmethod
    def _validate_openid(cls, v: Any) -> Any:
        return validate_field(
            "validation.member.openid_required",
            NotEmpty.require_not_empty,
            "openid",
            v,
            "社交用户的 openid 不能为空",
        )
