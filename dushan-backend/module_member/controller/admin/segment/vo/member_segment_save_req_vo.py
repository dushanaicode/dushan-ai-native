from typing import Annotated, Any

from pydantic import Field, field_validator

from framework.common.contracts import SnowflakeIdInput
from framework.common.enums import StatusEnum
from framework.common.schemas import BaseRequestVO
from framework.common.validator import InEnum, NotBlank, validate_field
from module_member.controller.admin.segment.vo.member_segment_rule_expression_vo import (
    MemberSegmentRuleExpressionVO,
)


class MemberSegmentSaveReqVO(BaseRequestVO):
    """管理后台 - 会员动态分群新增/修改 Request VO。"""

    id: Annotated[SnowflakeIdInput | None, Field(default=None, description="编号；新增时不传")]
    name: Annotated[str, Field(..., min_length=1, max_length=64, description="分群名称")]
    description: Annotated[str | None, Field(default=None, max_length=255, description="分群描述")]
    rule_expression: Annotated[
        MemberSegmentRuleExpressionVO, Field(..., description="分群规则表达式")
    ]
    status: Annotated[
        int,
        Field(default=StatusEnum.ENABLE.code, description="开启状态，参见 StatusEnum"),
    ]

    @field_validator("name", mode="before")
    @classmethod
    def _validate_name(cls, value: Any) -> Any:
        validate_field(
            "validation.member.segment_name_required",
            NotBlank.require_not_blank,
            "name",
            value,
            "分群名称不能为空",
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
