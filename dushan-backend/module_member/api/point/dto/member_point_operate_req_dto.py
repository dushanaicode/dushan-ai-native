from typing import Annotated, Any

from pydantic import Field, field_validator

from framework.common.schemas import BaseDTO
from framework.common.validator import NotBlank

_MAX_INT32 = 2_147_483_647


class MemberPointOperateReqDTO(BaseDTO):
    """会员积分变动跨模块请求 DTO。"""

    user_id: Annotated[int, Field(..., description="会员用户编号")]
    point: Annotated[int, Field(..., gt=0, le=_MAX_INT32, description="积分变动正整数")]
    biz_type: Annotated[int, Field(..., description="业务类型，参见 MemberPointBizTypeEnum")]
    biz_id: Annotated[str, Field(..., min_length=1, max_length=64, description="幂等业务编码")]
    title: Annotated[str | None, Field(default=None, max_length=128, description="自定义积分标题")]
    description: Annotated[
        str | None, Field(default=None, max_length=512, description="自定义积分描述")
    ]

    @field_validator("user_id", "point", "biz_type", mode="before")
    @classmethod
    def _reject_bool_int(cls, value: Any) -> Any:
        if isinstance(value, bool):
            raise ValueError("整数字段不能使用布尔值")
        return value

    @field_validator("biz_id", mode="before")
    @classmethod
    def _normalize_biz_id(cls, value: Any) -> Any:
        NotBlank.require_not_blank("biz_id", value, "业务编码不能为空白")
        return value.strip() if isinstance(value, str) else value
