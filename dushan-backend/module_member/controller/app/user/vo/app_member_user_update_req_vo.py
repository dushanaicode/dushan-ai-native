from __future__ import annotations

from typing import Annotated, Any

from pydantic import Field, field_validator, model_validator
from pydantic_core import PydanticCustomError

from framework.common.schemas import BaseRequestVO
from framework.common.validator import InEnum, validate_field
from module_system.definitions.enums.common.common_sex_enum import CommonSexEnum


class AppMemberUserUpdateReqVO(BaseRequestVO):
    """用户 App - 修改个人基本信息 Request VO（仅白名单字段）。"""

    nickname: Annotated[str | None, Field(default=None, max_length=30, description="会员昵称")]
    avatar: Annotated[str | None, Field(default=None, max_length=512, description="会员头像")]
    sex: Annotated[int | None, Field(default=None, description="性别，参见 CommonSexEnum")]

    @field_validator("nickname", mode="before")
    @classmethod
    def _strip_nickname(cls, v: Any) -> Any:
        return v.strip() if isinstance(v, str) else v

    @field_validator("avatar", mode="before")
    @classmethod
    def _normalize_avatar(cls, v: Any) -> Any:
        if isinstance(v, str):
            stripped = v.strip()
            return stripped or None
        return v

    @field_validator("sex", mode="after")
    @classmethod
    def _validate_sex(cls, v: int | None) -> int | None:
        return validate_field(
            "validation.member.invalid_gender",
            InEnum.require_in_enum,
            "sex",
            v,
            CommonSexEnum,
            "性别不在允许范围内",
        )

    @model_validator(mode="after")
    def _validate_explicit_nickname(self) -> AppMemberUserUpdateReqVO:
        if "nickname" in self.model_fields_set and not self.nickname:
            raise PydanticCustomError("validation.member.nickname_required", "会员昵称不能为空")
        return self
