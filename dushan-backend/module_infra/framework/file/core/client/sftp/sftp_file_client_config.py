from __future__ import annotations

from typing import Any

import asyncssh
from pydantic import Field, HttpUrl, field_validator
from pydantic_core import PydanticCustomError

from framework.common.validator import URL, NotEmpty, validate_field
from module_infra.framework.file.core.client.file_client_config import FileClientConfig


class SftpFileClientConfig(FileClientConfig):
    """Sftp 文件客户端的配置类"""

    base_path: str = Field(..., description="基础路径")
    domain: HttpUrl = Field(..., description="自定义域名")
    host: str = Field(..., description="主机地址")
    port: int = Field(..., description="主机端口", strict=True, ge=1, le=65535)
    username: str = Field(..., description="用户名")
    password: str = Field(..., description="密码")
    known_hosts: str = Field(
        ...,
        min_length=1,
        description="SSH known_hosts 文本内容，为安全连接所必需，生产环境必填",
    )

    @staticmethod
    def parse_known_hosts(raw: Any) -> asyncssh.SSHKnownHosts:
        """仅按文本内容解析 SSH known_hosts，不按本地路径打开，且报错不携带原文。"""
        if not isinstance(raw, str) or not raw.strip():
            raise PydanticCustomError(
                "validation.infra.file.known_hosts_required", "known_hosts 不能为空"
            )
        parsed: asyncssh.SSHKnownHosts | None = None
        try:
            parsed = asyncssh.import_known_hosts(raw)
        except (ValueError, asyncssh.KeyImportError):
            parsed = None
        if parsed is None:
            raise PydanticCustomError(
                "validation.infra.file.known_hosts_invalid",
                "known_hosts 格式无效，请填写有效的 SSH known_hosts 文本内容",
            )
        if not parsed._exact_entries and not parsed._pattern_entries:
            raise PydanticCustomError(
                "validation.infra.file.host_key_missing", "known_hosts 未包含有效的主机公钥条目"
            )
        return parsed

    @field_validator("known_hosts", mode="before")
    @classmethod
    def _validate_known_hosts(cls, v: Any) -> Any:
        validate_field(
            "validation.infra.file.known_hosts_required",
            NotEmpty.require_not_empty,
            field_name="known_hosts",
            value=v,
            error_msg="known_hosts 不能为空",
        )
        cls.parse_known_hosts(v)
        return v

    @field_validator("base_path", mode="before")
    @classmethod
    def _validate_base_path(cls, v: Any) -> Any:
        validate_field(
            "validation.infra.file.base_required",
            NotEmpty.require_not_empty,
            field_name="base_path",
            value=v,
            error_msg="基础路径不能为空",
        )
        return v

    @field_validator("domain", mode="before")
    @classmethod
    def _validate_domain(cls, v: Any) -> Any:
        validate_field(
            "validation.infra.file.domain_required",
            NotEmpty.require_not_empty,
            field_name="domain",
            value=v,
            error_msg="domain 不能为空",
        )
        validate_field(
            "validation.infra.file.domain_url",
            URL.require_url,
            field_name="domain",
            value=v,
            error_msg="domain 必须是 URL 格式",
        )
        return v

    @field_validator("host", mode="before")
    @classmethod
    def _validate_host(cls, v: Any) -> Any:
        validate_field(
            "validation.infra.file.host_required",
            NotEmpty.require_not_empty,
            field_name="host",
            value=v,
            error_msg="host 不能为空",
        )
        return v

    @field_validator("username", mode="before")
    @classmethod
    def _validate_username(cls, v: Any) -> Any:
        validate_field(
            "validation.infra.file.username_required",
            NotEmpty.require_not_empty,
            field_name="username",
            value=v,
            error_msg="用户名不能为空",
        )
        return v

    @field_validator("password", mode="before")
    @classmethod
    def _validate_password(cls, v: Any) -> Any:
        validate_field(
            "validation.infra.file.password_required",
            NotEmpty.require_not_empty,
            field_name="password",
            value=v,
            error_msg="密码不能为空",
        )
        return v
