from typing import Annotated, Any

from pydantic import Field, field_validator

from framework.common.schemas import BaseDTO
from framework.common.validator import NotBlank

_MAX_INT32 = 2_147_483_647


class MemberExperienceOperateReqDTO(BaseDTO):
    """会员经验增减跨模块请求 DTO。"""

    user_id: Annotated[int, Field(..., description="会员用户编号")]
    experience: Annotated[int, Field(..., gt=0, le=_MAX_INT32, description="经验变动正整数")]
    biz_type: Annotated[int, Field(..., description="业务类型，参见 MemberExperienceBizTypeEnum")]
    biz_id: Annotated[str, Field(..., min_length=1, max_length=64, description="业务编号")]

    @field_validator("user_id", "experience", "biz_type", mode="before")
    @classmethod
    def _reject_bool_int(cls, value: Any) -> Any:
        if isinstance(value, bool):
            raise ValueError("整数字段不能使用布尔值")
        return value

    @field_validator("biz_id", mode="before")
    @classmethod
    def _normalize_biz_id(cls, value: Any) -> Any:
        NotBlank.require_not_blank("biz_id", value, "业务编号不能为空白")
        return value.strip() if isinstance(value, str) else value
