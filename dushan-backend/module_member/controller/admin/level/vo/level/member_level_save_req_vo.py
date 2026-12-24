from typing import Annotated, Any

from pydantic import Field, field_validator
from pydantic_core import PydanticCustomError

from framework.common.contracts import SnowflakeIdInput
from framework.common.enums import StatusEnum
from framework.common.schemas import BaseRequestVO
from framework.common.validator import InEnum, NotBlank, validate_field

_MAX_INT32 = 2_147_483_647


class MemberLevelSaveReqVO(BaseRequestVO):
    """管理后台 - 会员等级新增/修改 Request VO。"""

    id: Annotated[SnowflakeIdInput | None, Field(default=None, description="编号；新增时不传")]
    name: Annotated[str, Field(..., min_length=1, max_length=64, description="等级名称")]
    level: Annotated[int, Field(..., gt=0, le=_MAX_INT32, description="等级序号")]
    experience: Annotated[int, Field(..., gt=0, le=_MAX_INT32, description="升级所需经验")]
    discount_percent: Annotated[int, Field(..., ge=0, le=100, description="享受折扣（0-100）")]
    icon: Annotated[str | None, Field(default=None, max_length=255, description="等级图标")]
    background_url: Annotated[
        str | None, Field(default=None, max_length=255, description="等级背景图")
    ]
    status: Annotated[int, Field(..., description="状态，参见 StatusEnum")]

    @field_validator("name", mode="before")
    @classmethod
    def _validate_name(cls, value: Any) -> Any:
        validate_field(
            "validation.member.level_name_required",
            NotBlank.require_not_blank,
            "name",
            value,
            "等级名称不能为空白",
        )
        return value

    @field_validator("icon", "background_url", mode="before")
    @classmethod
    def _normalize_optional_image_url(cls, value: Any) -> Any:
        if isinstance(value, str):
            stripped = value.strip()
            return None if not stripped else stripped
        return value

    @field_validator("level", "experience", "discount_percent", "status", mode="before")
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
