from typing import Annotated, Any

from pydantic import Field, field_validator

from framework.common.schemas import BaseDTO
from framework.common.validator import NotBlank

_MAX_INT32 = 2_147_483_647


class MemberAdminPointUpdateReqDTO(BaseDTO):
    """后台管理员调整会员积分跨模块请求 DTO。"""

    user_id: Annotated[int, Field(..., description="会员用户编号")]
    point: Annotated[
        int,
        Field(
            ...,
            ge=-_MAX_INT32,
            le=_MAX_INT32,
            description="变动积分：正数增加、负数扣减，不能为 0",
        ),
    ]
    biz_id: Annotated[
        str,
        Field(
            ...,
            min_length=1,
            max_length=64,
            description="调账幂等业务键",
        ),
    ]
    operator_id: Annotated[int | None, Field(default=None, description="操作管理员编号（可选）")]

    @field_validator("user_id", "point", "operator_id", mode="before")
    @classmethod
    def _reject_bool_int(cls, value: Any) -> Any:
        if isinstance(value, bool):
            raise ValueError("整数字段不能使用布尔值")
        return value

    @field_validator("point", mode="after")
    @classmethod
    def _reject_zero_point(cls, value: int) -> int:
        if value == 0:
            raise ValueError("变动积分不能为 0")
        return value

    @field_validator("biz_id", mode="before")
    @classmethod
    def _normalize_biz_id(cls, value: Any) -> Any:
        NotBlank.require_not_blank("biz_id", value, "调账业务键不能为空白")
        return value.strip() if isinstance(value, str) else value
