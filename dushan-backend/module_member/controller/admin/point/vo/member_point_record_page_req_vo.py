from typing import Annotated, Any

from pydantic import Field, field_validator
from pydantic_core import PydanticCustomError

from framework.common.contracts import DateTimeRangeInput, SnowflakeIdInput
from framework.common.page import PageQuery
from framework.common.validator import InEnum, validate_field
from module_member.definitions.enums.point.member_point_action_enum import MemberPointActionEnum
from module_member.definitions.enums.point.member_point_biz_type_enum import (
    MemberPointBizTypeEnum,
)


class MemberPointRecordPageReqVO(PageQuery):
    """管理后台 - 会员积分记录分页 Request VO。"""

    nickname: Annotated[str | None, Field(default=None, description="会员昵称，模糊匹配")]
    user_id: Annotated[SnowflakeIdInput | None, Field(default=None, description="会员用户编号")]
    biz_type: Annotated[
        int | None, Field(default=None, description="业务类型，参见 MemberPointBizTypeEnum")
    ]
    action: Annotated[
        int | None, Field(default=None, description="积分动作，参见 MemberPointActionEnum")
    ]
    title: Annotated[str | None, Field(default=None, description="积分标题，模糊匹配")]
    create_time: Annotated[
        DateTimeRangeInput | None, Field(default=None, exclude=True, description="创建时间范围")
    ]

    @field_validator("biz_type", "action", mode="before")
    @classmethod
    def _reject_bool_enum_values(cls, value: Any) -> Any:
        if isinstance(value, bool):
            raise PydanticCustomError("validation.member.enum_boolean", "枚举字段不能使用布尔值")
        return value

    @field_validator("biz_type", mode="after")
    @classmethod
    def _validate_biz_type(cls, value: int | None) -> int | None:
        validate_field(
            "validation.member.point_source",
            InEnum.require_in_enum,
            "biz_type",
            value,
            MemberPointBizTypeEnum,
            "积分业务类型不在允许范围内",
        )
        return value

    @field_validator("action", mode="after")
    @classmethod
    def _validate_action(cls, value: int | None) -> int | None:
        validate_field(
            "validation.member.point_action",
            InEnum.require_in_enum,
            "action",
            value,
            MemberPointActionEnum,
            "积分动作不在允许范围内",
        )
        return value
