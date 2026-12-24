from typing import Annotated, Any

from pydantic import Field, field_validator

from framework.common.contracts import SnowflakeIdInput
from framework.common.schemas import BaseRequestVO
from framework.common.validator import NotBlank, validate_field


class MemberTagUpdateReqVO(BaseRequestVO):
    """管理后台 - 会员标签更新 Request VO。"""

    id: Annotated[SnowflakeIdInput, Field(..., description="标签编号")]
    name: Annotated[str, Field(..., max_length=64, description="标签名称")]

    model_config = {"json_schema_extra": {"examples": [{"id": "1024", "name": "高价值"}]}}

    @field_validator("name", mode="before")
    @classmethod
    def _validate_name(cls, v: Any) -> Any:
        validate_field(
            "validation.member.tag_name_required",
            NotBlank.require_not_blank,
            "name",
            v,
            "标签名称不能为空白",
        )
        return v
