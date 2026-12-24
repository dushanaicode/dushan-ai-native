from typing import Annotated, Any

from pydantic import Field, field_validator

from framework.common.contracts import SnowflakeIdInput
from framework.common.schemas import BaseRequestVO
from framework.common.validator import NotBlank, validate_field


class MemberUserUpdateLevelReqVO(BaseRequestVO):
    """管理后台 - 会员用户修改等级 Request VO。"""

    id: Annotated[SnowflakeIdInput, Field(..., description="会员用户编号")]
    level_id: Annotated[
        SnowflakeIdInput | None,
        Field(..., description="会员等级编号，传 null 表示取消等级"),
    ]
    reason: Annotated[str, Field(..., max_length=255, description="修改原因")]

    @field_validator("reason", mode="before")
    @classmethod
    def _validate_reason(cls, value: Any) -> Any:
        validate_field(
            "validation.member.reason_required",
            NotBlank.require_not_blank,
            "reason",
            value,
            "修改原因不能为空",
        )
        return value.strip() if isinstance(value, str) else value
