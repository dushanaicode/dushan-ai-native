from typing import Annotated

from pydantic import Field, field_validator

from framework.common.contracts import DateTimeRangeInput, SnowflakeIdInput
from framework.common.enums import StatusEnum
from framework.common.page import PageQuery
from framework.common.validator import InEnum, validate_field


class MemberUserPageReqVO(PageQuery):
    """管理后台 - 会员用户分页查询 Request VO。"""

    mobile: Annotated[str | None, Field(default=None, description="手机号码，模糊匹配")]
    email: Annotated[str | None, Field(default=None, description="邮箱，模糊匹配")]
    nickname: Annotated[str | None, Field(default=None, description="会员昵称，模糊匹配")]
    status: Annotated[int | None, Field(default=None, description="状态，参见 StatusEnum")]
    login_date: Annotated[
        DateTimeRangeInput | None, Field(default=None, exclude=True, description="最后登录时间范围")
    ]
    create_time: Annotated[
        DateTimeRangeInput | None, Field(default=None, exclude=True, description="创建时间范围")
    ]
    tag_ids: Annotated[
        list[SnowflakeIdInput] | None, Field(default=None, description="会员标签编号列表")
    ]
    level_id: Annotated[SnowflakeIdInput | None, Field(default=None, description="会员等级编号")]
    group_id: Annotated[SnowflakeIdInput | None, Field(default=None, description="会员分组编号")]

    @field_validator("status", mode="after")
    @classmethod
    def _validate_status(cls, v: int | None) -> int | None:
        validate_field(
            "validation.member.invalid_status",
            InEnum.require_in_enum,
            "status",
            v,
            StatusEnum,
            "状态不在允许范围内",
        )
        return v
