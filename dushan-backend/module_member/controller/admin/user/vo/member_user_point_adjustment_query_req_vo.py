from typing import Annotated, Any

from pydantic import Field, field_validator

from framework.common.contracts import SnowflakeIdInput
from framework.common.schemas import BaseRequestVO
from framework.common.validator import NotBlank, validate_field


class MemberUserPointAdjustmentQueryReqVO(BaseRequestVO):
    """管理后台 - 按业务键核对会员积分调账结果 Request VO。"""

    user_id: Annotated[SnowflakeIdInput, Field(..., description="会员用户编号")]
    biz_id: Annotated[
        str,
        Field(..., min_length=1, max_length=64, description="调账幂等业务键"),
    ]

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
