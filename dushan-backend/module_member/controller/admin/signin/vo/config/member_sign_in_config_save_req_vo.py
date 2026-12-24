from typing import Annotated, Any, Self

from pydantic import Field, field_validator, model_validator
from pydantic_core import PydanticCustomError

from framework.common.contracts import SnowflakeIdInput
from framework.common.enums import StatusEnum
from framework.common.schemas import BaseRequestVO
from framework.common.validator import InEnum, validate_field

_MAX_INT32 = 2_147_483_647


class MemberSignInConfigSaveReqVO(BaseRequestVO):
    """管理后台 - 签到规则新增/修改 Request VO。"""

    id: Annotated[SnowflakeIdInput | None, Field(default=None, description="编号；新增时不传")]
    day: Annotated[int, Field(..., ge=1, le=_MAX_INT32, description="签到第几天")]
    point: Annotated[int, Field(..., ge=0, le=_MAX_INT32, description="奖励积分")]
    experience: Annotated[int, Field(..., ge=0, le=_MAX_INT32, description="奖励经验")]
    status: Annotated[int, Field(..., description="状态，参见 StatusEnum")]

    @field_validator("day", "point", "experience", "status", mode="before")
    @classmethod
    def _reject_bool_int(cls, value: Any) -> Any:
        if isinstance(value, bool):
            raise PydanticCustomError(
                "validation.member.integer_required", "整数字段不能使用布尔值"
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

    @model_validator(mode="after")
    def _validate_award(self) -> Self:
        """签到奖励积分与经验不能同时为 0。"""
        if self.point == 0 and self.experience == 0:
            raise PydanticCustomError(
                "validation.member.check_in_reward", "签到奖励积分和经验不能同时为 0"
            )
        return self
