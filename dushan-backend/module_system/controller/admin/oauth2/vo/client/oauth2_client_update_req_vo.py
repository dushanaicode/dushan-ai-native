import re
from typing import Annotated, Any

from pydantic import Field, field_validator
from pydantic_core import PydanticCustomError

from framework.common.contracts import (
    SnowflakeIdInput,
)
from framework.common.enums import StatusEnum, UserTypeEnum
from framework.common.schemas import BaseRequestVO
from framework.common.validator import URL, InEnum, NotNull, validate_field
from module_system.definitions.enums.oauth2.oauth2_grant_type_enum import OAuth2GrantTypeEnum


class OAuth2ClientUpdateReqVO(BaseRequestVO):
    """管理后台 - OAuth2 客户端整包更新 Request VO（必须显式提交授权集合、绑定主体类型与读取版本）"""

    id: Annotated[SnowflakeIdInput, Field(..., description="编号")]
    client_id: Annotated[str, Field(..., max_length=255, description="客户端ID")]
    secret: Annotated[
        str | None, Field(None, description="客户端密钥（留空或省略表示保持原密钥不变）")
    ]
    name: Annotated[str, Field(..., max_length=255, description="应用名称")]
    logo: Annotated[str, Field(..., max_length=255, description="应用图标")]
    description: Annotated[str | None, Field(None, max_length=255, description="应用描述")]
    status: Annotated[int, Field(..., description="状态，参见 StatusEnum 枚举")]
    user_type: Annotated[int, Field(..., description="绑定的用户类型，参见 UserTypeEnum 枚举")]
    access_token_validity_seconds: Annotated[
        int, Field(..., gt=0, le=2147483647, description="访问令牌的有效期")
    ]
    refresh_token_validity_seconds: Annotated[
        int, Field(..., gt=0, le=2147483647, description="刷新令牌的有效期")
    ]
    redirect_uris: Annotated[list[str], Field(..., description="可重定向的 URI 地址")]
    authorized_grant_types: Annotated[
        list[str], Field(..., description="授权类型，参见 OAuth2GrantTypeEnum 枚举")
    ]
    scopes: Annotated[list[str], Field(..., description="授权范围，清空时显式传空数组")]
    auto_approve_scopes: Annotated[
        list[str], Field(..., description="自动通过的授权范围，清空时显式传空数组")
    ]
    authorities: Annotated[list[str], Field(..., description="权限，清空时显式传空数组")]
    resource_ids: Annotated[list[str], Field(..., description="资源，清空时显式传空数组")]
    additional_information: Annotated[
        str | None, Field(None, max_length=255, description="附加信息")
    ]
    credential_revision: Annotated[int, Field(..., ge=0, description="客户端凭据基线版本")]
    model_config = {
        "json_schema_extra": {
            "examples": [
                {
                    "id": "1024",
                    "clientId": "lele",
                    "name": "乐乐",
                    "logo": "https://www.dushan.info/xx.png",
                    "description": "我是一个应用",
                    "status": 1,
                    "userType": 2,
                    "accessTokenValiditySeconds": 8640,
                    "refreshTokenValiditySeconds": 8640000,
                    "redirectUris": ["https://www.dushan.info"],
                    "authorizedGrantTypes": ["password"],
                    "scopes": ["user_info"],
                    "autoApproveScopes": ["user_info"],
                    "authorities": ["system:user:query"],
                    "resourceIds": ["1024"],
                    "additionalInformation": '{"lele": true}',
                    "credentialRevision": 1,
                }
            ]
        }
    }

    @staticmethod
    def _validate_string_list(value: Any, *, field_name: str, label: str) -> Any:
        validate_field(
            f"validation.system.{field_name}_required",
            NotNull.require_not_null,
            field_name=field_name,
            value=value,
            error_msg=f"{label}不能为空",
        )
        if not isinstance(value, list):
            raise PydanticCustomError(
                f"validation.system.{field_name}_list", f"{label}必须是一个列表"
            )
        return value

    @field_validator("id", mode="before")
    @classmethod
    def _validate_id(cls, v: Any) -> Any:
        validate_field(
            "validation.system.client_record_required",
            NotNull.require_not_null,
            field_name="id",
            value=v,
            error_msg="客户端主键编号不能为空",
        )
        return v

    @field_validator("client_id", mode="before")
    @classmethod
    def _validate_client_id(cls, v: Any) -> Any:
        validate_field(
            "validation.system.client_number_required",
            NotNull.require_not_null,
            field_name="client_id",
            value=v,
            error_msg="客户端编号不能为空",
        )
        return v

    @field_validator("secret", mode="before")
    @classmethod
    def _validate_secret(cls, v: Any) -> Any:
        if v is None:
            return None
        if not isinstance(v, str) or not 32 <= len(v) <= 255 or re.fullmatch(r"[!-~]+", v) is None:
            raise PydanticCustomError(
                "validation.system.client_secret_format",
                "客户端密钥须为32至255位无空白ASCII可打印字符",
            )
        if (
            sum(
                bool(re.search(pattern, v))
                for pattern in (r"[a-z]", r"[A-Z]", r"\d", r"[^A-Za-z0-9]")
            )
            < 3
        ):
            raise PydanticCustomError(
                "validation.system.client_secret_strength",
                "客户端密钥须至少包含大小写字母、数字、符号中的三类",
            )
        return v

    @field_validator("name", mode="before")
    @classmethod
    def _validate_name(cls, v: Any) -> Any:
        validate_field(
            "validation.system.app_name_required",
            NotNull.require_not_null,
            field_name="name",
            value=v,
            error_msg="应用名不能为空",
        )
        return v

    @field_validator("logo", mode="before")
    @classmethod
    def _validate_logo(cls, v: Any) -> Any:
        validate_field(
            "validation.system.app_logo_required",
            NotNull.require_not_null,
            field_name="logo",
            value=v,
            error_msg="应用图标不能为空",
        )
        validate_field(
            "validation.system.app_logo_invalid",
            URL.require_url,
            field_name="logo",
            value=v,
            error_msg="应用图标的地址无法识别",
        )
        return v

    @field_validator("status", mode="before")
    @classmethod
    def _validate_status(cls, v: Any) -> Any:
        validate_field(
            "validation.system.status_required",
            NotNull.require_not_null,
            field_name="status",
            value=v,
            error_msg="状态不能为空",
        )
        validate_field(
            "validation.system.status_invalid",
            InEnum.require_in_enum,
            field_name="status",
            value=v,
            enum_class=StatusEnum,
            error_msg="状态必须在指定范围",
        )
        return v

    @field_validator("user_type", mode="before")
    @classmethod
    def _validate_user_type(cls, v: Any) -> Any:
        validate_field(
            "validation.system.client_user_type_required",
            NotNull.require_not_null,
            field_name="user_type",
            value=v,
            error_msg="绑定的用户类型不能为空",
        )
        validate_field(
            "validation.system.client_user_type_invalid",
            InEnum.require_in_enum,
            field_name="user_type",
            value=v,
            enum_class=UserTypeEnum,
            error_msg="绑定的用户类型必须在指定范围",
        )
        return v

    @field_validator("access_token_validity_seconds", mode="before")
    @classmethod
    def _validate_access_token_validity_seconds(cls, v: Any) -> Any:
        validate_field(
            "validation.system.access_token_duration_required",
            NotNull.require_not_null,
            field_name="access_token_validity_seconds",
            value=v,
            error_msg="访问令牌的有效期不能为空",
        )
        if type(v) is not int:
            raise PydanticCustomError(
                "validation.system.access_token_duration_integer", "访问令牌的有效期必须为整数"
            )
        return v

    @field_validator("refresh_token_validity_seconds", mode="before")
    @classmethod
    def _validate_refresh_token_validity_seconds(cls, v: Any) -> Any:
        validate_field(
            "validation.system.refresh_token_duration_required",
            NotNull.require_not_null,
            field_name="refresh_token_validity_seconds",
            value=v,
            error_msg="刷新令牌的有效期不能为空",
        )
        if type(v) is not int:
            raise PydanticCustomError(
                "validation.system.refresh_token_duration_integer", "刷新令牌的有效期必须为整数"
            )
        return v

    @field_validator("redirect_uris", mode="before")
    @classmethod
    def _validate_redirect_uris(cls, v: Any) -> Any:
        return cls._validate_string_list(v, field_name="redirect_uris", label="可重定向的 URI 地址")

    @field_validator("authorized_grant_types", mode="before")
    @classmethod
    def _validate_authorized_grant_types(cls, v: Any) -> Any:
        cls._validate_string_list(v, field_name="authorized_grant_types", label="授权类型")
        allowed_codes = [member.code for member in OAuth2GrantTypeEnum]
        for grant_type in v:
            try:
                InEnum.require_in_enum(
                    field_name="authorized_grant_types",
                    value=grant_type,
                    enum_class=OAuth2GrantTypeEnum,
                )
            except PydanticCustomError as error:
                raise PydanticCustomError(
                    "validation.system.grant_invalid",
                    f"授权类型 '{grant_type}' 必须在指定范围 {allowed_codes}",
                    {"args": (grant_type, allowed_codes)},
                ) from error
        return v

    @field_validator("scopes", mode="before")
    @classmethod
    def _validate_scopes(cls, v: Any) -> Any:
        return cls._validate_string_list(v, field_name="scopes", label="授权范围")

    @field_validator("auto_approve_scopes", mode="before")
    @classmethod
    def _validate_auto_approve_scopes(cls, v: Any) -> Any:
        return cls._validate_string_list(
            v, field_name="auto_approve_scopes", label="自动通过的授权范围"
        )

    @field_validator("authorities", mode="before")
    @classmethod
    def _validate_authorities(cls, v: Any) -> Any:
        return cls._validate_string_list(v, field_name="authorities", label="权限")

    @field_validator("resource_ids", mode="before")
    @classmethod
    def _validate_resource_ids(cls, v: Any) -> Any:
        return cls._validate_string_list(v, field_name="resource_ids", label="资源")

    @field_validator("credential_revision", mode="before")
    @classmethod
    def _validate_credential_revision(cls, v: Any) -> Any:
        validate_field(
            "validation.system.credential_revision_required",
            NotNull.require_not_null,
            field_name="credential_revision",
            value=v,
            error_msg="客户端凭据版本不能为空",
        )
        if type(v) is not int or v < 0:
            raise PydanticCustomError(
                "validation.system.credential_revision_invalid", "客户端凭据版本必须为非负整数"
            )
        return v
