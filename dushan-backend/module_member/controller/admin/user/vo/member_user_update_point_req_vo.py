from typing import Annotated, Any

from pydantic import Field, field_validator
from pydantic_core import PydanticCustomError

from framework.common.contracts import SnowflakeIdInput
from framework.common.schemas import BaseRequestVO
from framework.common.validator import NotBlank, validate_field

_MAX_INT32 = 2_147_483_647


class MemberUserUpdatePointReqVO(BaseRequestVO):
    """管理后台 - 会员用户修改积分 Request VO。"""

    id: Annotated[SnowflakeIdInput, Field(..., description="会员用户编号")]
    change_point: Annotated[
        int,
        Field(
            ...,
            ge=-_MAX_INT32,
            le=_MAX_INT32,
            description="变动积分，正数为增加，负数为减少，不能为 0",
        ),
    ]
    biz_id: Annotated[
        str,
        Field(
            ...,
            min_length=1,
            max_length=64,
            description="调账幂等业务键，同一次调账意图重试须复用同一业务键",
        ),
    ]

    @field_validator("change_point", mode="before")
    @classmethod
    def _reject_bool_int(cls, value: Any) -> Any:
        if isinstance(value, bool):
            raise PydanticCustomError(
                "validation.member.integer_required", "整数字段不能使用布尔值"
            )
        return value

    @field_validator("change_point", mode="after")
    @classmethod
    def _reject_zero_point(cls, value: int) -> int:
        if value == 0:
            raise PydanticCustomError("validation.member.zero_points", "变动积分不能为 0")
        return value

    @field_validator("biz_id", mode="before")
    @classmethod
    def _normalize_biz_id(cls, value: Any) -> Any:
        validate_field(
            "validation.member.adjustment_id_required",
            NotBlank.require_not_blank,
            "biz_id",
            value,
            "调账业务键不能为空白",
        )
        return value.strip() if isinstance(value, str) else value
