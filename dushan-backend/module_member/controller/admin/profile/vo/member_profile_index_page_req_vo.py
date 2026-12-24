from typing import Annotated

from pydantic import Field, field_validator

from framework.common.contracts import DateTimeRangeInput
from framework.common.enums import StatusEnum
from framework.common.page import PageQuery
from framework.common.validator import InEnum, validate_field
from module_member.definitions.enums.profile.member_profile_index_category_enum import (
    MemberProfileIndexCategoryEnum,
)
from module_member.definitions.enums.profile.member_profile_index_data_type_enum import (
    MemberProfileIndexDataTypeEnum,
)


class MemberProfileIndexPageReqVO(PageQuery):
    """管理后台 - 会员画像指标分页查询 Request VO。"""

    code: Annotated[str | None, Field(default=None, description="指标编码，模糊匹配")]
    name: Annotated[str | None, Field(default=None, description="指标名称，模糊匹配")]
    category: Annotated[
        str | None,
        Field(default=None, description="指标分类，参见 MemberProfileIndexCategoryEnum"),
    ]
    data_type: Annotated[
        str | None,
        Field(default=None, description="数据类型，参见 MemberProfileIndexDataTypeEnum"),
    ]
    status: Annotated[int | None, Field(default=None, description="开启状态，参见 StatusEnum")]
    create_time: Annotated[
        DateTimeRangeInput | None, Field(default=None, exclude=True, description="创建时间范围")
    ]

    @field_validator("category", mode="after")
    @classmethod
    def _validate_category(cls, value: str | None) -> str | None:
        validate_field(
            "validation.member.metric_category",
            InEnum.require_in_enum,
            "category",
            value,
            MemberProfileIndexCategoryEnum,
            "指标分类不在允许范围内",
        )
        return value

    @field_validator("data_type", mode="after")
    @classmethod
    def _validate_data_type(cls, value: str | None) -> str | None:
        validate_field(
            "validation.member.data_type",
            InEnum.require_in_enum,
            "data_type",
            value,
            MemberProfileIndexDataTypeEnum,
            "数据类型不在允许范围内",
        )
        return value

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
