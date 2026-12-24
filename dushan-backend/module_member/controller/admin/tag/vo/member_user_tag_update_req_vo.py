from typing import Annotated

from pydantic import Field, field_validator

from framework.common.contracts import SnowflakeIdInput
from framework.common.schemas import BaseRequestVO
from framework.common.validator import InEnum, UniqueItems, validate_field
from module_member.definitions.enums.tag.member_tag_action_enum import MemberTagActionEnum


class MemberUserTagUpdateReqVO(BaseRequestVO):
    """管理后台 - 批量给会员打标或移出标签 Request VO。"""

    user_ids: Annotated[
        list[SnowflakeIdInput],
        Field(..., min_length=1, max_length=200, description="会员用户编号列表"),
    ]
    tag_ids: Annotated[
        list[SnowflakeIdInput],
        Field(..., min_length=1, max_length=100, description="标签编号列表"),
    ]
    action: Annotated[str, Field(..., description="操作类型，参见 MemberTagActionEnum")]

    model_config = {
        "json_schema_extra": {
            "examples": [{"userIds": ["1001"], "tagIds": ["2001"], "action": "add"}]
        }
    }

    @field_validator("user_ids", mode="after")
    @classmethod
    def _validate_user_ids(cls, v: list[int]) -> list[int]:
        validate_field(
            "validation.member.duplicate_members",
            UniqueItems.require_unique,
            "user_ids",
            v,
            "会员用户编号不能重复",
        )
        return v

    @field_validator("tag_ids", mode="after")
    @classmethod
    def _validate_tag_ids(cls, v: list[int]) -> list[int]:
        validate_field(
            "validation.member.duplicate_tags",
            UniqueItems.require_unique,
            "tag_ids",
            v,
            "标签编号不能重复",
        )
        return v

    @field_validator("action", mode="after")
    @classmethod
    def _validate_action(cls, v: str) -> str:
        validate_field(
            "validation.member.tag_action",
            InEnum.require_in_enum,
            "action",
            v,
            MemberTagActionEnum,
            "操作类型不在允许范围内",
        )
        return v
