from typing import Annotated, Any

from pydantic import Field, field_validator

from framework.common.contracts import SnowflakeIdInput
from framework.common.enums import StatusEnum
from framework.common.schemas import BaseRequestVO
from framework.common.validator import InEnum, NotBlank, validate_field


class MemberGroupUpdateReqVO(BaseRequestVO):
    """管理后台 - 会员分组更新 Request VO。"""

    id: Annotated[SnowflakeIdInput, Field(..., description="分组编号")]
    name: Annotated[str, Field(..., max_length=64, description="分组名称")]
    remark: Annotated[str | None, Field(default=None, max_length=255, description="备注")]
    status: Annotated[int, Field(..., description="状态，参见 StatusEnum")]

    model_config = {
        "json_schema_extra": {
            "examples": [
                {"id": "1024", "name": "核心会员", "remark": "高活跃客户分组", "status": 1}
            ]
        }
    }

    @field_validator("name", mode="before")
    @classmethod
    def _validate_name(cls, v: Any) -> Any:
        validate_field(
            "validation.member.group_name_required",
            NotBlank.require_not_blank,
            "name",
            v,
            "分组名称不能为空白",
        )
        return v

    @field_validator("status", mode="after")
    @classmethod
    def _validate_status(cls, v: int) -> int:
        validate_field(
            "validation.member.invalid_status",
            InEnum.require_in_enum,
            "status",
            v,
            StatusEnum,
            "状态不在允许范围内",
        )
        return v
