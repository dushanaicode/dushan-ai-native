from __future__ import annotations

import ipaddress
from typing import Annotated, Any

from pydantic import Field, field_validator, model_validator

from framework.common.schemas import BaseDTO
from framework.common.validator import InEnum, Mobile, NotEmpty, NotNull
from module_system.definitions.enums.sms.sms_scene_enum import SmsSceneEnum


class SmsCodeUseReqDTO(BaseDTO):
    """短信验证码的使用 Request DTO"""

    mobile: Annotated[str | None, Field(default=None, description="手机号")]
    scene: Annotated[int | None, Field(default=None, description="发送场景")]
    code: Annotated[str | None, Field(default=None, description="验证码")]
    used_ip: Annotated[str | None, Field(default=None, description="使用 IP")]
    user_id: Annotated[int | None, Field(default=None, description="绑定主体编号")]
    credential_revision: Annotated[int | None, Field(default=None, description="绑定凭据版本")]

    @field_validator("mobile", mode="before")
    @classmethod
    def _validate_mobile(cls, v: Any) -> Any:
        NotEmpty.require_not_empty(field_name="mobile", value=v, error_msg="手机号不能为空")
        return Mobile.require_mobile(field_name="mobile", value=v, error_msg="手机号格式不正确")

    @field_validator("scene", mode="before")
    @classmethod
    def _validate_scene(cls, v: Any) -> Any:
        NotNull.require_not_null(field_name="scene", value=v, error_msg="发送场景不能为空")
        return InEnum.require_in_enum(
            field_name="scene",
            value=v,
            enum_class=SmsSceneEnum,
            error_msg="发送场景必须是指定范围内",
        )

    @field_validator("code", mode="before")
    @classmethod
    def _validate_code(cls, v: Any) -> Any:
        return NotEmpty.require_not_empty(field_name="code", value=v, error_msg="验证码不能为空")

    @field_validator("used_ip", mode="before")
    @classmethod
    def _validate_used_ip(cls, v: Any) -> Any:
        raw = NotEmpty.require_not_empty(
            field_name="used_ip", value=v, error_msg="使用 IP 不能为空"
        )
        if not isinstance(raw, str):
            raise ValueError("使用 IP 必须为字符串")
        candidate = raw.strip()
        if not candidate or len(candidate) > 64:
            raise ValueError("使用 IP 格式无效")
        try:
            ipaddress.ip_address(candidate)
        except ValueError as error:
            raise ValueError("使用 IP 格式无效") from error
        return candidate

    @field_validator("user_id", mode="before")
    @classmethod
    def _validate_user_id(cls, v: Any) -> Any:
        if v is None:
            return None
        if isinstance(v, bool) or not isinstance(v, int) or v <= 0:
            raise ValueError("绑定主体编号必须为正整数")
        return v

    @field_validator("credential_revision", mode="before")
    @classmethod
    def _validate_credential_revision(cls, v: Any) -> Any:
        if v is None:
            return None
        if isinstance(v, bool) or not isinstance(v, int) or v < 0:
            raise ValueError("绑定凭据版本必须为非负整数")
        return v

    @model_validator(mode="after")
    def _validate_subject_binding_pair(self) -> SmsCodeUseReqDTO:
        if (self.user_id is None) != (self.credential_revision is None):
            raise ValueError("绑定主体编号与凭据版本必须同时提供或同时为空")
        return self
