from typing import Annotated, Any

from pydantic import Field, field_validator
from pydantic_core import PydanticCustomError

from framework.common.contracts import DateTimeRangeInput, SnowflakeIdInput
from framework.common.page import PageQuery
from framework.common.validator import InEnum, validate_field
from module_member.definitions.enums.level.member_experience_biz_type_enum import (
    MemberExperienceBizTypeEnum,
)


class MemberExperienceRecordPageReqVO(PageQuery):
    """管理后台 - 会员经验记录分页 Request VO。"""

    user_id: Annotated[SnowflakeIdInput | None, Field(default=None, description="会员用户编号")]
    nickname: Annotated[str | None, Field(default=None, description="会员昵称，模糊匹配")]
    biz_id: Annotated[str | None, Field(default=None, description="业务编号")]
    biz_type: Annotated[
        int | None,
        Field(default=None, description="业务类型，参见 MemberExperienceBizTypeEnum"),
    ]
    title: Annotated[str | None, Field(default=None, description="标题，模糊匹配")]
    create_time: Annotated[
        DateTimeRangeInput | None, Field(default=None, exclude=True, description="创建时间范围")
    ]

    @field_validator("biz_type", mode="before")
    @classmethod
    def _reject_bool_biz_type(cls, value: Any) -> Any:
        if isinstance(value, bool):
            raise PydanticCustomError(
                "validation.member.business_type_boolean", "业务类型不能使用布尔值"
            )
        return value

    @field_validator("biz_type", mode="after")
    @classmethod
    def _validate_biz_type(cls, value: int | None) -> int | None:
        validate_field(
            "validation.member.experience_source",
            InEnum.require_in_enum,
            "biz_type",
            value,
            MemberExperienceBizTypeEnum,
            "经验业务类型不在允许范围内",
        )
        return value
