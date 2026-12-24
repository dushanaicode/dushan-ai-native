from typing import Annotated

from pydantic import Field, field_validator

from framework.common.schemas import BaseRequestVO
from framework.common.validator import InEnum, validate_field
from module_system.definitions.enums.social.social_type_enum import SocialTypeEnum


class AppSocialUserGetReqVO(BaseRequestVO):
    """用户 App - 查询社交绑定 Request VO。"""

    type: Annotated[int, Field(..., description="社交平台类型，参见 SocialTypeEnum")]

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
