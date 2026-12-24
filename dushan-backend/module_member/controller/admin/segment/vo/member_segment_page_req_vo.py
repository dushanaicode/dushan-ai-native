from typing import Annotated

from pydantic import Field, field_validator

from framework.common.contracts import DateTimeRangeInput
from framework.common.enums import StatusEnum
from framework.common.page import PageQuery
from framework.common.validator import InEnum, validate_field


class MemberSegmentPageReqVO(PageQuery):
    """管理后台 - 会员动态分群分页查询 Request VO。"""

    name: Annotated[str | None, Field(default=None, description="分群名称，模糊匹配")]
    status: Annotated[int | None, Field(default=None, description="开启状态，参见 StatusEnum")]
    create_time: Annotated[
        DateTimeRangeInput | None, Field(default=None, exclude=True, description="创建时间范围")
    ]

    @field_validator("status", mode="after")
    @classmethod
    def _validate_status(cls, value: int | None) -> int | None:
        validate_field(
            "validation.member.invalid_status",
            InEnum.require_in_enum,
            "status",
            value,
            StatusEnum,
            "状态不在允许范围内",
        )
        return value
