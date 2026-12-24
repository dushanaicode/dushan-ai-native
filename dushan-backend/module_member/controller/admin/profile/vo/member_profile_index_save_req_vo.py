from typing import Annotated, Any

from pydantic import Field, field_validator

from framework.common.contracts import SnowflakeIdInput
from framework.common.enums import StatusEnum
from framework.common.schemas import BaseRequestVO
from framework.common.validator import InEnum, NotBlank, validate_field
from module_member.definitions.enums.profile.member_profile_index_category_enum import (
    MemberProfileIndexCategoryEnum,
)
from module_member.definitions.enums.profile.member_profile_index_data_type_enum import (
    MemberProfileIndexDataTypeEnum,
)


class MemberProfileIndexSaveReqVO(BaseRequestVO):
    """管理后台 - 会员画像指标新增/修改 Request VO。"""

    id: Annotated[SnowflakeIdInput | None, Field(default=None, description="编号；新增时不传")]
    code: Annotated[str, Field(..., min_length=1, max_length=64, description="指标编码")]
    name: Annotated[str, Field(..., min_length=1, max_length=64, description="指标名称")]
    category: Annotated[
        str,
        Field(..., description="指标分类，参见 MemberProfileIndexCategoryEnum"),
    ]
    data_type: Annotated[
        str,
        Field(..., description="数据类型，参见 MemberProfileIndexDataTypeEnum"),
    ]
    source_type: Annotated[str, Field(..., min_length=1, max_length=32, description="数据来源类型")]
    source_config: Annotated[
        dict[str, Any] | None, Field(default=None, description="数据来源配置（JSON）")
    ]
    description: Annotated[str | None, Field(default=None, max_length=255, description="指标描述")]
    status: Annotated[
        int,
        Field(default=StatusEnum.ENABLE.code, description="开启状态，参见 StatusEnum"),
    ]

    @field_validator("code", mode="before")
    @classmethod
    def _validate_code(cls, value: Any) -> Any:
        validate_field(
            "validation.member.metric_code_required",
            NotBlank.require_not_blank,
            "code",
            value,
            "指标编码不能为空",
        )
        return value

    @field_validator("name", mode="before")
    @classmethod
    def _validate_name(cls, value: Any) -> Any:
        validate_field(
            "validation.member.metric_name_required",
            NotBlank.require_not_blank,
            "name",
            value,
            "指标名称不能为空",
        )
        return value

    @field_validator("source_type", mode="before")
    @classmethod
    def _validate_source_type(cls, value: Any) -> Any:
        validate_field(
            "validation.member.source_type_required",
            NotBlank.require_not_blank,
            "source_type",
            value,
            "数据来源类型不能为空",
        )
        return value

    @field_validator("category", mode="after")
    @classmethod
    def _validate_category(cls, value: str) -> str:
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
    def _validate_data_type(cls, value: str) -> str:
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
    def _validate_status(cls, value: int) -> int:
        validate_field(
            "validation.member.invalid_status",
            InEnum.require_in_enum,
            "status",
            value,
            StatusEnum,
            "状态不在允许范围内",
        )
        return value
