from typing import Annotated, Any

from pydantic import Field, field_validator
from pydantic_core import PydanticCustomError

from framework.common.enums import StatusEnum
from framework.common.schemas import BaseRequestVO
from framework.common.validator import InEnum, validate_field


class MemberLevelListReqVO(BaseRequestVO):
    """管理后台 - 会员等级列表筛选 Request VO。"""

    name: Annotated[
        str | None, Field(default=None, max_length=64, description="等级名称，模糊匹配")
    ]
    status: Annotated[int | None, Field(default=None, description="状态，参见 StatusEnum")]

    @field_validator("status", mode="before")
    @classmethod
    def _reject_bool_status(cls, value: Any) -> Any:
        if isinstance(value, bool):
            raise PydanticCustomError("validation.member.status_boolean", "状态不能使用布尔值")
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
