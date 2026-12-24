from __future__ import annotations

from datetime import date
from typing import Annotated, Any

from pydantic import Field, field_validator, model_validator
from pydantic_core import PydanticCustomError

from framework.common.contracts import SnowflakeIdInput
from framework.common.enums import StatusEnum
from framework.common.schemas import BaseRequestVO
from framework.common.validator import Email, InEnum, Mobile, validate_field
from module_system.definitions.enums.common.common_sex_enum import CommonSexEnum


class MemberUserUpdateReqVO(BaseRequestVO):
    """管理后台 - 会员用户更新 Request VO（等级调整须走独立接口）。"""

    id: Annotated[SnowflakeIdInput, Field(..., description="会员编号")]
    mobile: Annotated[str | None, Field(default=None, description="手机号码")]
    email: Annotated[str | None, Field(default=None, max_length=50, description="邮箱")]
    status: Annotated[int | None, Field(default=None, description="状态，参见 StatusEnum")]
    nickname: Annotated[str | None, Field(default=None, max_length=30, description="会员昵称")]
    avatar: Annotated[str | None, Field(default=None, max_length=512, description="会员头像")]
    name: Annotated[str | None, Field(default=None, max_length=30, description="真实姓名")]
    sex: Annotated[int | None, Field(default=None, description="性别，参见 CommonSexEnum")]
    birthday: Annotated[date | None, Field(default=None, description="出生日期")]
    area_id: Annotated[int | None, Field(default=None, ge=1, description="所在地编号")]
    mark: Annotated[str | None, Field(default=None, max_length=255, description="会员备注")]
    tag_ids: Annotated[
        list[SnowflakeIdInput] | None, Field(default=None, description="会员标签编号列表")
    ]
    group_id: Annotated[SnowflakeIdInput | None, Field(default=None, description="会员分组编号")]

    @field_validator("nickname", mode="before")
    @classmethod
    def _strip_nickname(cls, v: Any) -> Any:
        return v.strip() if isinstance(v, str) else v

    @field_validator("mobile", "email", "avatar", "name", "mark", mode="before")
    @classmethod
    def _normalize_optional_text(cls, v: Any) -> Any:
        if isinstance(v, str):
            stripped = v.strip()
            return stripped or None
        return v

    @field_validator("mobile", mode="after")
    @classmethod
    def _validate_mobile(cls, v: str | None) -> str | None:
        return validate_field(
            "validation.member.invalid_mobile",
            Mobile.require_mobile,
            "mobile",
            v,
            "手机号格式不正确",
        )

    @field_validator("email", mode="after")
    @classmethod
    def _validate_email(cls, v: str | None) -> str | None:
        return validate_field(
            "validation.member.invalid_email", Email.require_email, "email", v, "邮箱格式不正确"
        )

    @field_validator("status", mode="after")
    @classmethod
    def _validate_status(cls, v: int | None) -> int | None:
        return validate_field(
            "validation.member.invalid_status",
            InEnum.require_in_enum,
            "status",
            v,
            StatusEnum,
            "状态不在允许范围内",
        )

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
    def _validate_explicit_fields(self) -> MemberUserUpdateReqVO:
        if not (self.model_fields_set - {"id"}):
            raise PydanticCustomError(
                "validation.member.update_required", "至少需要提供一个待更新字段"
            )
        if "status" in self.model_fields_set and self.status is None:
            raise PydanticCustomError("validation.member.status_required", "状态不能为空")
        if "nickname" in self.model_fields_set and not self.nickname:
            raise PydanticCustomError("validation.member.nickname_required", "会员昵称不能为空")
        if "tag_ids" in self.model_fields_set and self.tag_ids is None:
            raise PydanticCustomError(
                "validation.member.null_tags",
                "会员标签不能为 null，未修改请省略字段，清空请传空数组",
            )
        return self
