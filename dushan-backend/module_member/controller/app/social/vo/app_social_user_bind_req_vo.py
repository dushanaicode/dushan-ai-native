from typing import Annotated, Any

from pydantic import Field, field_validator

from framework.common.schemas import BaseRequestVO
from framework.common.validator import InEnum, NotEmpty, validate_field
from module_system.definitions.enums.social.social_type_enum import SocialTypeEnum


class AppSocialUserBindReqVO(BaseRequestVO):
    """用户 App - 社交绑定 Request VO。"""

    type: Annotated[int, Field(..., description="社交平台类型，参见 SocialTypeEnum")]
    code: Annotated[str, Field(..., description="社交授权码")]
    state: Annotated[str, Field(..., description="社交授权 state")]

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

    @field_validator("code", mode="before")
    @classmethod
    def _validate_code(cls, v: Any) -> Any:
        return validate_field(
            "validation.member.authorization_code_required",
            NotEmpty.require_not_empty,
            "code",
            v,
            "授权码不能为空",
        )

    @field_validator("state", mode="before")
    @classmethod
    def _validate_state(cls, v: Any) -> Any:
        return validate_field(
            "validation.member.state_required",
            NotEmpty.require_not_empty,
            "state",
            v,
            "state 不能为空",
        )
