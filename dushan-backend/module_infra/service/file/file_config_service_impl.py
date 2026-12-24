import asyncio
import hashlib
import os
import posixpath
from collections.abc import AsyncIterator, Mapping
from contextlib import asynccontextmanager
from pathlib import Path, PurePosixPath
from typing import Any
from urllib.parse import urlsplit
from uuid import uuid4

import aioftp
import asyncssh
from botocore import exceptions as botocore_exceptions
from fastapi.exceptions import RequestValidationError
from loguru import logger
from pydantic import TypeAdapter, ValidationError
from sqlalchemy import select

from framework.common.enums import StatusEnum
from framework.common.exception import (
    ConfigurationException,
    GlobalErrorCodeConstants,
    ServiceException,
)
from framework.common.utils import CleanupUtils
from framework.starter_database.public import (
    SessionProvider,
    transactional,
)
from framework.starter_di.public import (
    Inject,
    service,
)
from module_infra.config.file_storage_settings import FileStorageSettings
from module_infra.dal.dataobject.file.file_config_do import FileConfigDO
from module_infra.dal.mapper.file.file_config_mapper import FileConfigMapper
from module_infra.dal.mapper.file.file_mapper import FileMapper
from module_infra.definitions.constants.error_code_constants import ErrorCodeConstants
from module_infra.framework.file.core.client.file_client import FileClient
from module_infra.framework.file.core.client.file_client_factory import FileClientFactory
from module_infra.framework.file.core.client.ftp.ftp_file_client import FtpFileClient
from module_infra.framework.file.core.client.sftp.sftp_file_client import SftpFileClient
from module_infra.framework.file.core.enums.file_storage_enum import FileStorageEnum
from module_infra.service.file.file_config_service import FileConfigService

_CONNECTION_TEST_ERRORS: tuple[type[Exception], ...] = (
    OSError,
    NotImplementedError,
    aioftp.StatusCodeError,
    asyncssh.Error,
    asyncssh.PasswordChangeRequired,
    botocore_exceptions.ClientError,
    botocore_exceptions.ConnectionError,
    botocore_exceptions.HTTPClientError,
    botocore_exceptions.BaseEndpointResolverError,
    botocore_exceptions.EndpointProviderError,
    botocore_exceptions.InvalidEndpointConfigurationError,
    botocore_exceptions.InvalidDNSNameError,
    botocore_exceptions.NoCredentialsError,
    botocore_exceptions.PartialCredentialsError,
    botocore_exceptions.CredentialRetrievalError,
    botocore_exceptions.NoAuthTokenError,
    botocore_exceptions.UnknownCredentialError,
)


@service(interface=FileConfigService)
class FileConfigServiceImpl(FileConfigService):
    _BOOL_ADAPTER = TypeAdapter(bool)
    _LOCATION_FIELDS: dict[FileStorageEnum, tuple[str, ...]] = {
        FileStorageEnum.DB: (),
        FileStorageEnum.LOCAL: ("base_path",),
        FileStorageEnum.FTP: ("host", "port", "base_path"),
        FileStorageEnum.SFTP: ("host", "port", "base_path"),
        FileStorageEnum.S3: ("endpoint", "bucket", "region"),
    }

    mapper: FileConfigMapper = Inject()
    files: FileMapper = Inject()
    factory: FileClientFactory = Inject()
    database: SessionProvider = Inject()
    storage_settings: FileStorageSettings = Inject()

    @staticmethod
    def _require_config_mapping(config: Any, *, existing: bool) -> Mapping[str, Any]:
        if not isinstance(config, Mapping):
            if existing:
                raise ConfigurationException(
                    msg="已有存储配置数据损坏", message_key="infra.file.existing_config_corrupt"
                )
            raise ConfigurationException(
                msg="新存储配置数据损坏", message_key="infra.file.new_config_corrupt"
            )
        return config

    @staticmethod
    def _require_config_value(config: Mapping[str, Any], field: str, *, existing: bool) -> Any:
        if field not in config or config[field] is None:
            if existing:
                raise ConfigurationException(
                    msg="已有存储配置缺少必有字段: {}",
                    message_key="infra.file.existing_config_missing_field",
                    format_args=(field,),
                )
            raise ConfigurationException(
                msg="新存储配置缺少必有字段: {}",
                message_key="infra.file.new_config_missing_field",
                format_args=(field,),
            )
        return config[field]

    @staticmethod
    def _canonical_local_path(base_path: str) -> Path:
        try:
            resolved = Path(base_path).resolve()
        except (OSError, RuntimeError) as error:
            raise ConfigurationException(
                msg="本地存储基础路径无效", message_key="validation.infra.file.local_path_invalid"
            ) from error
        return Path(os.path.normcase(str(resolved)))

    @staticmethod
    def _canonical_posix_path(base_path: str) -> PurePosixPath:
        stripped = base_path.strip()
        if not stripped or "\x00" in stripped:
            raise ConfigurationException(
                msg="远程存储基础路径无效", message_key="infra.file.remote_path_invalid"
            )
        normalized = posixpath.normpath("/" + stripped.lstrip("/"))
        if normalized.startswith("//"):
            normalized = "/" + normalized.lstrip("/")
        return PurePosixPath(normalized)

    @staticmethod
    def _canonical_url(raw: str, *, allow_default_https: bool) -> str:
        stripped = raw.strip()
        if "://" in stripped:
            scheme_part, rest = stripped.split("://", 1)
            lower_scheme = scheme_part.lower()
            if lower_scheme not in {"http", "https"}:
                raise ValueError(f"不支持的 URL 协议: {scheme_part}")
            with_scheme = f"{lower_scheme}://{rest}"
        elif allow_default_https:
            with_scheme = f"https://{stripped}"
        else:
            raise ValueError("URL 缺少 http 或 https 协议")
        parts = urlsplit(with_scheme)
        scheme = parts.scheme.lower()
        if scheme not in {"http", "https"} or not parts.hostname:
            raise ValueError("URL 格式无效")
        port = parts.port
        hostname = parts.hostname.lower()
        if ":" in hostname:
            hostname = f"[{hostname}]"
        if port is not None and not (
            (scheme == "http" and port == 80) or (scheme == "https" and port == 443)
        ):
            netloc = f"{hostname}:{port}"
        else:
            netloc = hostname
        userinfo = ""
        if parts.username is not None or parts.password is not None:
            user = parts.username if parts.username is not None else ""
            userinfo = f"{user}:{parts.password}@" if parts.password is not None else f"{user}@"
        path = parts.path.rstrip("/")
        result = f"{scheme}://{userinfo}{netloc}{path}"
        if parts.query:
            result = f"{result}?{parts.query}"
        if parts.fragment:
            result = f"{result}#{parts.fragment}"
        return result

    @classmethod
    def _try_canonical_url(cls, raw: str, *, allow_default_https: bool) -> str | None:
        try:
            return cls._canonical_url(raw, allow_default_https=allow_default_https)
        except ValueError:
            return None

    @classmethod
    def _canonical_s3_endpoint(cls, endpoint: str) -> str:
        try:
            return cls._canonical_url(endpoint, allow_default_https=True)
        except ValueError as error:
            raise ConfigurationException(
                msg="对象存储节点地址格式无效", message_key="infra.file.endpoint_invalid"
            ) from error

    @classmethod
    def _canonical_domain(cls, domain: str | None) -> str | None:
        if domain is None:
            return None
        stripped = str(domain).strip()
        if not stripped:
            return None
        try:
            return cls._canonical_url(stripped, allow_default_https=False)
        except ValueError as error:
            raise ConfigurationException(
                msg="存储访问域名格式无效", message_key="infra.file.domain_invalid"
            ) from error

    @staticmethod
    def _paths_overlap(first: Path, second: Path) -> bool:
        return first == second or first.is_relative_to(second) or second.is_relative_to(first)

    @staticmethod
    def _posix_paths_overlap(first: PurePosixPath, second: PurePosixPath) -> bool:
        return first == second or first.is_relative_to(second) or second.is_relative_to(first)

    def _validate_local_base_path(self, base_path: str) -> None:
        allowed_root = self.storage_settings.resolved_local_root()
        try:
            resolved = Path(base_path).resolve()
            raw_abs = Path(os.path.abspath(base_path))
        except (OSError, RuntimeError):
            raise RequestValidationError(
                [
                    {
                        "type": "validation.infra.file.local_path_invalid",
                        "loc": ("body", "config", "basePath"),
                        "msg": "本地存储基础路径无效",
                    }
                ]
            ) from None
        if not resolved.is_relative_to(allowed_root):
            raise RequestValidationError(
                [
                    {
                        "type": "validation.infra.file.path_outside_root",
                        "loc": ("body", "config", "basePath"),
                        "msg": "本地存储基础路径必须位于允许的存储根目录内",
                    }
                ]
            )
        for ancestor in (raw_abs, *raw_abs.parents):
            if os.path.islink(ancestor) or os.path.isjunction(ancestor):
                try:
                    link_target = ancestor.resolve()
                except (OSError, RuntimeError):
                    raise RequestValidationError(
                        [
                            {
                                "type": "validation.infra.file.path_outside_root",
                                "loc": ("body", "config", "basePath"),
                                "msg": "本地存储基础路径必须位于允许的存储根目录内",
                            }
                        ]
                    ) from None
                if not link_target.is_relative_to(allowed_root) and not allowed_root.is_relative_to(
                    link_target
                ):
                    raise RequestValidationError(
                        [
                            {
                                "type": "validation.infra.file.path_outside_root",
                                "loc": ("body", "config", "basePath"),
                                "msg": "本地存储基础路径必须位于允许的存储根目录内",
                            }
                        ]
                    )

    @classmethod
    def _location_field_equal(
        cls, kind: FileStorageEnum, field: str, old_value: Any, new_value: Any
    ) -> bool:
        if kind is FileStorageEnum.LOCAL and field == "base_path":
            return cls._canonical_local_path(str(old_value)) == cls._canonical_local_path(
                str(new_value)
            )
        if kind in {FileStorageEnum.FTP, FileStorageEnum.SFTP}:
            if field == "host":
                return str(old_value).strip().lower() == str(new_value).strip().lower()
            if field == "base_path":
                return cls._canonical_posix_path(str(old_value)) == cls._canonical_posix_path(
                    str(new_value)
                )
            return old_value == new_value
        if kind is FileStorageEnum.S3:
            if field == "endpoint":
                return cls._canonical_s3_endpoint(str(old_value)) == cls._canonical_s3_endpoint(
                    str(new_value)
                )
            if field in {"bucket", "region"}:
                return str(old_value).strip() == str(new_value).strip()
        return old_value == new_value

    @classmethod
    def _storage_location_changed(cls, storage, old_config, new_config) -> bool:
        old_values = cls._require_config_mapping(old_config, existing=True)
        new_values = cls._require_config_mapping(new_config, existing=False)
        kind = FileStorageEnum.from_code(storage)
        for field in cls._LOCATION_FIELDS[kind]:
            old_value = cls._require_config_value(old_values, field, existing=True)
            new_value = cls._require_config_value(new_values, field, existing=False)
            if not cls._location_field_equal(kind, field, old_value, new_value):
                return True
        return False

    @classmethod
    def _incoming_location_value_parseable(
        cls, kind: FileStorageEnum, field: str, value: Any
    ) -> bool:
        if field == "port":
            return type(value) is int and 1 <= value <= 65535
        if not isinstance(value, str) or not value.strip() or "\x00" in value:
            return False
        if kind is FileStorageEnum.LOCAL and field == "base_path":
            try:
                Path(value).resolve()
            except (OSError, RuntimeError):
                return False
            return True
        if kind is FileStorageEnum.S3 and field == "endpoint":
            return cls._try_canonical_url(value, allow_default_https=True) is not None
        return True

    @classmethod
    def _incoming_location_changed(cls, storage, old_config, incoming_values) -> bool:
        old_values = cls._require_config_mapping(old_config, existing=True)
        kind = FileStorageEnum.from_code(storage)
        for field in cls._LOCATION_FIELDS[kind]:
            if field not in incoming_values or incoming_values[field] is None:
                continue
            incoming_value = incoming_values[field]
            if not cls._incoming_location_value_parseable(kind, field, incoming_value):
                continue
            old_value = cls._require_config_value(old_values, field, existing=True)
            if not cls._location_field_equal(kind, field, old_value, incoming_value):
                return True
        return False

    @classmethod
    def _s3_path_style_flag(cls, config: Mapping[str, Any]) -> bool:
        if "enable_path_style_access" not in config:
            return False
        raw = config["enable_path_style_access"]
        if not isinstance(raw, bool):
            raise ConfigurationException(
                msg="已有存储配置 enable_path_style_access 无效",
                message_key="infra.file.path_style_invalid",
            )
        return raw

    @classmethod
    def _domain_changed(cls, storage, old_config, new_config) -> bool:
        old_values = cls._require_config_mapping(old_config, existing=True)
        new_values = cls._require_config_mapping(new_config, existing=False)
        kind = FileStorageEnum.from_code(storage)
        if kind is FileStorageEnum.S3:
            old_domain = old_values["domain"] if "domain" in old_values else None
            new_domain = new_values["domain"] if "domain" in new_values else None
            canonical_old = cls._canonical_domain(old_domain)
            canonical_new = cls._canonical_domain(new_domain)
            if canonical_old != canonical_new:
                return True
            if canonical_old is None:
                return cls._s3_path_style_flag(old_values) != cls._s3_path_style_flag(new_values)
            return False
        old_domain = cls._require_config_value(old_values, "domain", existing=True)
        new_domain = cls._require_config_value(new_values, "domain", existing=False)
        return cls._canonical_domain(old_domain) != cls._canonical_domain(new_domain)

    @classmethod
    def has_upload_target_changed(
        cls,
        snapshot: FileConfigDO,
        current: FileConfigDO,
        *,
        public_file: bool,
    ) -> bool:
        """比对上传前配置快照与当前已锁定配置行是否发生存储目标或公开访问地址变化。"""
        if (
            current.id != snapshot.id
            or current.status != StatusEnum.ENABLE.code
            or current.storage != snapshot.storage
        ):
            return True
        if cls._storage_location_changed(snapshot.storage, snapshot.config, current.config):
            return True
        if public_file and cls._domain_changed(snapshot.storage, snapshot.config, current.config):
            return True
        return False

    @classmethod
    def _normalize_incoming_keys(
        cls, storage: int, values: Any
    ) -> tuple[FileStorageEnum, type, dict[str, Any], dict[str, str]]:
        try:
            kind = FileStorageEnum.from_code(storage)
            model = kind.config_class
        except ValueError as error:
            raise RequestValidationError(
                [
                    {
                        "type": "validation.infra.file.storage_invalid",
                        "loc": ("body", "storage"),
                        "msg": str(error),
                    }
                ]
            ) from error
        if not isinstance(values, Mapping):
            raise RequestValidationError(
                [{"type": "dict_type", "loc": ("body", "config"), "msg": "存储配置必须为对象"}]
            )
        aliases = {
            field.alias: name
            for name, field in model.model_fields.items()
            if field.alias is not None
        }
        names_to_aliases = {name: alias for alias, name in aliases.items()}
        normalized = {
            (aliases[key] if key in aliases else key): value for key, value in values.items()
        }
        return kind, model, normalized, names_to_aliases

    @classmethod
    def _apply_secret_inheritance(
        cls,
        kind: FileStorageEnum,
        incoming: dict[str, Any],
        previous: Mapping[str, Any],
        names_to_aliases: Mapping[str, str],
    ) -> None:
        prev = cls._require_config_mapping(previous, existing=True)
        missing_errors: list[dict[str, Any]] = []

        def _add_missing(field: str, message_key: str, msg: str) -> None:
            alias = names_to_aliases[field] if field in names_to_aliases else field
            missing_errors.append(
                {
                    "type": message_key,
                    "loc": ("body", "config", alias),
                    "msg": msg,
                }
            )

        if kind is FileStorageEnum.FTP:
            prev_host = str(cls._require_config_value(prev, "host", existing=True)).strip().lower()
            prev_port = cls._require_config_value(prev, "port", existing=True)
            prev_user = str(cls._require_config_value(prev, "username", existing=True)).strip()
            prev_pass = cls._require_config_value(prev, "password", existing=True)
            host_valid = (
                "host" in incoming
                and isinstance(incoming["host"], str)
                and bool(incoming["host"].strip())
            )
            port_valid = (
                "port" in incoming
                and type(incoming["port"]) is int
                and 1 <= incoming["port"] <= 65535
            )
            user_valid = (
                "username" in incoming
                and isinstance(incoming["username"], str)
                and bool(incoming["username"].strip())
            )
            target_inputs_valid = host_valid and port_valid and user_valid
            same_target = (
                target_inputs_valid
                and incoming["host"].strip().lower() == prev_host
                and incoming["port"] == prev_port
                and incoming["username"].strip() == prev_user
            )
            if "password" not in incoming:
                if same_target:
                    incoming["password"] = prev_pass
                elif target_inputs_valid:
                    _add_missing(
                        "password",
                        "validation.infra.file.ftp_password_required",
                        "更换存储接收端或认证主体时必须重新提供密码",
                    )
        elif kind is FileStorageEnum.SFTP:
            prev_host = str(cls._require_config_value(prev, "host", existing=True)).strip().lower()
            prev_port = cls._require_config_value(prev, "port", existing=True)
            prev_user = str(cls._require_config_value(prev, "username", existing=True)).strip()
            prev_known = str(cls._require_config_value(prev, "known_hosts", existing=True)).strip()
            prev_pass = cls._require_config_value(prev, "password", existing=True)
            host_valid = (
                "host" in incoming
                and isinstance(incoming["host"], str)
                and bool(incoming["host"].strip())
            )
            port_valid = (
                "port" in incoming
                and type(incoming["port"]) is int
                and 1 <= incoming["port"] <= 65535
            )
            user_valid = (
                "username" in incoming
                and isinstance(incoming["username"], str)
                and bool(incoming["username"].strip())
            )
            known_valid = (
                "known_hosts" in incoming
                and isinstance(incoming["known_hosts"], str)
                and bool(incoming["known_hosts"].strip())
            )
            target_inputs_valid = host_valid and port_valid and user_valid and known_valid
            same_target = (
                target_inputs_valid
                and incoming["host"].strip().lower() == prev_host
                and incoming["port"] == prev_port
                and incoming["username"].strip() == prev_user
                and incoming["known_hosts"].strip() == prev_known
            )
            if "password" not in incoming:
                if same_target:
                    incoming["password"] = prev_pass
                elif target_inputs_valid:
                    _add_missing(
                        "password",
                        "validation.infra.file.sftp_password_required",
                        "更换存储接收端、认证主体或主机信任配置时必须重新提供密码",
                    )
        elif kind is FileStorageEnum.S3:
            prev_endpoint = cls._canonical_s3_endpoint(
                str(cls._require_config_value(prev, "endpoint", existing=True))
            )
            prev_bucket = str(cls._require_config_value(prev, "bucket", existing=True)).strip()
            prev_region = str(cls._require_config_value(prev, "region", existing=True)).strip()
            prev_ak = cls._require_config_value(prev, "access_key", existing=True)
            prev_sk = cls._require_config_value(prev, "access_secret", existing=True)
            if "enable_path_style_access" in prev:
                raw_prev_path_style = prev["enable_path_style_access"]
                if not isinstance(raw_prev_path_style, bool):
                    raise ConfigurationException(
                        msg="已有存储配置 enable_path_style_access 无效",
                        message_key="infra.file.path_style_invalid",
                    )
                prev_path_style = raw_prev_path_style
            else:
                prev_path_style = False

            path_style_valid = True
            if "enable_path_style_access" in incoming:
                try:
                    new_path_style = cls._BOOL_ADAPTER.validate_python(
                        incoming["enable_path_style_access"]
                    )
                except ValidationError:
                    path_style_valid = False
                    new_path_style = None
            else:
                new_path_style = False

            incoming_endpoint = (
                cls._try_canonical_url(incoming["endpoint"], allow_default_https=True)
                if "endpoint" in incoming
                and isinstance(incoming["endpoint"], str)
                and bool(incoming["endpoint"].strip())
                else None
            )
            bucket_valid = (
                "bucket" in incoming
                and isinstance(incoming["bucket"], str)
                and bool(incoming["bucket"].strip())
            )
            region_valid = (
                "region" in incoming
                and isinstance(incoming["region"], str)
                and bool(incoming["region"].strip())
            )
            receiver_inputs_valid = (
                incoming_endpoint is not None and bucket_valid and region_valid and path_style_valid
            )
            same_receiver = (
                receiver_inputs_valid
                and incoming_endpoint == prev_endpoint
                and incoming["bucket"].strip() == prev_bucket
                and incoming["region"].strip() == prev_region
                and new_path_style == prev_path_style
            )
            if receiver_inputs_valid and not same_receiver:
                if "access_key" not in incoming:
                    _add_missing(
                        "access_key",
                        "validation.infra.file.new_access_key",
                        "更换对象存储接收端时必须重新提供访问密钥",
                    )
                if "access_secret" not in incoming:
                    _add_missing(
                        "access_secret",
                        "validation.infra.file.new_access_secret",
                        "更换对象存储接收端时必须重新提供访问密钥密码",
                    )
            elif same_receiver:
                if "access_key" not in incoming:
                    incoming["access_key"] = prev_ak
                    same_principal = True
                else:
                    same_principal = (
                        isinstance(incoming["access_key"], str)
                        and incoming["access_key"] == prev_ak
                    )
                if "access_secret" not in incoming:
                    if same_principal:
                        incoming["access_secret"] = prev_sk
                    else:
                        _add_missing(
                            "access_secret",
                            "validation.infra.file.account_secret",
                            "更换认证主体时必须重新提供访问密钥密码",
                        )

        if missing_errors:
            raise RequestValidationError(missing_errors)

    @classmethod
    def _config(cls, storage, values, previous=None):
        kind, model, normalized, names_to_aliases = cls._normalize_incoming_keys(storage, values)
        if previous is not None:
            if kind is FileStorageEnum.S3:
                for field in ("domain", "enable_path_style_access"):
                    if field not in normalized and field in previous:
                        normalized[field] = previous[field]
            cls._apply_secret_inheritance(kind, normalized, previous, names_to_aliases)
        try:
            return model.model_validate(normalized).model_dump(mode="json", by_alias=False)
        except ValidationError as error:
            errors = [
                {
                    **item,
                    "loc": (
                        "body",
                        "config",
                        *(
                            (names_to_aliases[part] if part in names_to_aliases else part)
                            if index == 0
                            else part
                            for index, part in enumerate(item["loc"])
                        ),
                    ),
                }
                for item in error.errors(include_url=False, include_input=False)
            ]
            raise RequestValidationError(errors) from error

    def _ensure_isolated_storage_root(
        self,
        storage: int,
        new_config: Mapping[str, Any],
        existing_configs: list[FileConfigDO],
        *,
        exclude_id: int | None,
    ) -> None:
        kind = FileStorageEnum.from_code(storage)
        if kind is FileStorageEnum.DB:
            return
        for other in existing_configs:
            if exclude_id is not None and other.id == exclude_id:
                continue
            if other.storage != storage:
                continue
            other_cfg = self._require_config_mapping(other.config, existing=True)
            if kind is FileStorageEnum.LOCAL:
                new_root = self._canonical_local_path(
                    str(self._require_config_value(new_config, "base_path", existing=False))
                )
                other_root = self._canonical_local_path(
                    str(self._require_config_value(other_cfg, "base_path", existing=True))
                )
                if self._paths_overlap(new_root, other_root):
                    raise ServiceException(
                        GlobalErrorCodeConstants.CONFLICT,
                        msg="本地存储基础路径与已有文件配置重叠",
                        message_key="infra.file.local_overlap",
                    )
            elif kind in {FileStorageEnum.FTP, FileStorageEnum.SFTP}:
                new_host = (
                    str(self._require_config_value(new_config, "host", existing=False))
                    .strip()
                    .lower()
                )
                other_host = (
                    str(self._require_config_value(other_cfg, "host", existing=True))
                    .strip()
                    .lower()
                )
                new_port = self._require_config_value(new_config, "port", existing=False)
                other_port = self._require_config_value(other_cfg, "port", existing=True)
                if new_host == other_host and new_port == other_port:
                    new_root = self._canonical_posix_path(
                        str(self._require_config_value(new_config, "base_path", existing=False))
                    )
                    other_root = self._canonical_posix_path(
                        str(self._require_config_value(other_cfg, "base_path", existing=True))
                    )
                    if self._posix_paths_overlap(new_root, other_root):
                        raise ServiceException(
                            GlobalErrorCodeConstants.CONFLICT,
                            msg="远程存储基础路径与已有文件配置重叠",
                            message_key="infra.file.remote_overlap",
                        )
            elif kind is FileStorageEnum.S3:
                new_endpoint = self._canonical_s3_endpoint(
                    str(self._require_config_value(new_config, "endpoint", existing=False))
                )
                other_endpoint = self._canonical_s3_endpoint(
                    str(self._require_config_value(other_cfg, "endpoint", existing=True))
                )
                new_bucket = str(
                    self._require_config_value(new_config, "bucket", existing=False)
                ).strip()
                other_bucket = str(
                    self._require_config_value(other_cfg, "bucket", existing=True)
                ).strip()
                if new_endpoint == other_endpoint and new_bucket == other_bucket:
                    raise ServiceException(
                        GlobalErrorCodeConstants.CONFLICT,
                        msg="对象存储端点与存储桶已被其他文件配置占用",
                        message_key="infra.file.bucket_in_use",
                    )

    @transactional
    async def create_file_config(self, create_req_vo):
        config = self._config(create_req_vo.storage, create_req_vo.config)
        if create_req_vo.storage == FileStorageEnum.LOCAL.code:
            self._validate_local_base_path(config["base_path"])
        existing_configs = await self.mapper.select_all_for_update()
        self._ensure_isolated_storage_root(
            create_req_vo.storage, config, existing_configs, exclude_id=None
        )
        row = FileConfigDO(
            **create_req_vo.to_write_dict(
                fields={"name", "storage", "remark"}, exclude_unset=False
            ),
            config=config,
            master=False,
        )
        await self.mapper.insert(row)
        return row.id

    @transactional
    async def update_file_config(self, update_req_vo):
        existing_configs = await self.mapper.select_all_for_update()
        old = next((row for row in existing_configs if row.id == update_req_vo.id), None)
        if old is None:
            raise ServiceException(ErrorCodeConstants.FILE_CONFIG_DATA_NOT_EXISTS)
        values = update_req_vo.to_write_dict(fields={"id", "name", "storage", "remark"})
        file_count = await self.files.select_count_by_config_id(old.id)
        if update_req_vo.storage != old.storage and file_count > 0:
            raise ServiceException(
                ErrorCodeConstants.FILE_CONFIG_HAS_FILE,
                msg="该配置下存在文件，不允许修改存储位置",
                message_key="infra.file.location_in_use",
            )
        if update_req_vo.storage == old.storage and file_count > 0:
            _, _, incoming, _ = self._normalize_incoming_keys(
                update_req_vo.storage, update_req_vo.config
            )
            if self._incoming_location_changed(update_req_vo.storage, old.config, incoming):
                raise ServiceException(
                    ErrorCodeConstants.FILE_CONFIG_HAS_FILE,
                    msg="该配置下存在文件，不允许修改存储位置",
                    message_key="infra.file.location_in_use",
                )
        new_config = self._config(
            update_req_vo.storage,
            update_req_vo.config,
            old.config if update_req_vo.storage == old.storage else None,
        )
        if (
            update_req_vo.storage == old.storage
            and self._storage_location_changed(update_req_vo.storage, old.config, new_config)
            and file_count > 0
        ):
            raise ServiceException(
                ErrorCodeConstants.FILE_CONFIG_HAS_FILE,
                msg="该配置下存在文件，不允许修改存储位置",
                message_key="infra.file.location_in_use",
            )
        if (
            update_req_vo.storage == old.storage
            and self._domain_changed(update_req_vo.storage, old.config, new_config)
            and file_count > 0
            and await self.files.select_public_count_by_config_id(old.id) > 0
        ):
            raise ServiceException(
                ErrorCodeConstants.FILE_CONFIG_HAS_FILE,
                msg="该配置下存在公开文件，不允许直接修改访问域名",
                message_key="infra.file.domain_in_use",
            )
        if update_req_vo.storage == FileStorageEnum.LOCAL.code:
            self._validate_local_base_path(new_config["base_path"])
        self._ensure_isolated_storage_root(
            update_req_vo.storage, new_config, existing_configs, exclude_id=old.id
        )
        values["config"] = new_config
        await self.mapper.update_by_id(FileConfigDO(**values))
        self.database.after_commit(lambda: self.factory.evict(old.id), name="file-config-update")

    @transactional
    async def update_file_config_master(self, file_config_id):
        row = await self._require(file_config_id)
        if row.status != StatusEnum.ENABLE.code:
            raise ServiceException(ErrorCodeConstants.FILE_CONFIG_DATA_NOT_EXISTS)
        async with self.database.transaction() as session:
            await session.execute(
                select(FileConfigDO.id).order_by(FileConfigDO.id).with_for_update()
            )
            await self.mapper.update_by_condition({"master": False}, FileConfigDO.master.is_(True))
            await self.mapper.update_by_id(FileConfigDO(id=file_config_id, master=True))

    @transactional
    async def delete_file_config(self, file_config_id):
        row = await self.mapper.select_by_id_for_update(file_config_id)
        if row is None:
            raise ServiceException(ErrorCodeConstants.FILE_CONFIG_DATA_NOT_EXISTS)
        if row.master:
            raise ServiceException(ErrorCodeConstants.FILE_CONFIG_DELETE_FAIL_MASTER)
        if await self.files.select_count_by_config_id(file_config_id):
            raise ServiceException(ErrorCodeConstants.FILE_CONFIG_HAS_FILE)
        await self.mapper.delete_by_id(file_config_id)
        self.database.after_commit(
            lambda: self.factory.evict(file_config_id), name="file-config-delete"
        )

    @transactional
    async def delete_file_config_batch(self, ids):
        ordered_ids = sorted(set(ids))
        if not ordered_ids:
            return 0
        locked_rows = await self.mapper.select_by_ids_for_update(ordered_ids)
        rows_by_id = {row.id: row for row in locked_rows}
        for identifier in ordered_ids:
            if identifier not in rows_by_id:
                raise ServiceException(ErrorCodeConstants.FILE_CONFIG_DATA_NOT_EXISTS)
            row = rows_by_id[identifier]
            if row.master:
                raise ServiceException(ErrorCodeConstants.FILE_CONFIG_DELETE_FAIL_MASTER)
            if await self.files.select_count_by_config_id(identifier):
                raise ServiceException(ErrorCodeConstants.FILE_CONFIG_HAS_FILE)
        for identifier in ordered_ids:
            await self.mapper.delete_by_id(identifier)
            self.database.after_commit(
                lambda cid=identifier: self.factory.evict(cid),
                name="file-config-delete",
            )
        return len(ordered_ids)

    async def get_file_config(self, file_config_id):
        return await self.mapper.select_by_id(file_config_id)

    async def get_file_config_page(self, page_req_vo):
        return await self.mapper.select_page(page_req_vo)

    async def get_file_config_list(self):
        return await self.mapper.select_enabled_list()

    async def test_file_config(self, file_config_id):
        try:
            client = await self.get_file_client(file_config_id)
            if client is None:
                raise ServiceException(ErrorCodeConstants.FILE_CONFIG_DATA_NOT_EXISTS)
            if isinstance(client, (FtpFileClient, SftpFileClient)):
                # 这两种协议不能按写入身份删除，避免主动留下不可安全清理的探测文件。
                raise ServiceException(ErrorCodeConstants.FILE_CONFIG_TEST_FAILED)
            path = "connection-test/" + uuid4().hex + ".txt"
            content = b"dushan storage connection test"
            try:
                url, rollback = await client.upload(path, content, "text/plain")
            except (
                asyncio.CancelledError,
                TimeoutError,
                botocore_exceptions.HTTPClientError,
                botocore_exceptions.ConnectionError,
            ):
                logger.warning(
                    "连接探测写入结果待核：config_id={}，path_sha256={}，reason=write_unconfirmed",
                    file_config_id,
                    hashlib.sha256(path.encode()).hexdigest(),
                )
                raise
            try:
                if await client.get_content(path) != content:
                    raise OSError("文件存储读写内容不一致")
            finally:
                if rollback is None:
                    reason = "no_object_identity"
                else:
                    cleanup_error, cancellation = await CleanupUtils.run_cancellation_safe_cleanup(
                        rollback, "清理文件连接探测对象"
                    )
                    if cancellation is not None:
                        raise cancellation
                    reason = "cleanup_failed" if cleanup_error is not None else None
                if reason is not None:
                    logger.warning(
                        "连接探测对象保留待核：config_id={}，path_sha256={}，reason={}",
                        file_config_id,
                        hashlib.sha256(path.encode()).hexdigest(),
                        reason,
                    )
            if reason is not None:
                raise ServiceException(ErrorCodeConstants.FILE_CONFIG_TEST_FAILED)
            return url
        except _CONNECTION_TEST_ERRORS as error:
            raise ServiceException(ErrorCodeConstants.FILE_CONFIG_TEST_FAILED) from error

    @asynccontextmanager
    async def lease_file_client_with_snapshot(
        self, config_id: int
    ) -> AsyncIterator[tuple[FileClient, FileConfigDO] | None]:
        row = (
            await self.mapper.select_by_master()
            if config_id == 0
            else await self.mapper.select_by_id(config_id)
        )
        if row is None or row.status != StatusEnum.ENABLE.code:
            yield None
            return
        snapshot = FileConfigDO(
            id=row.id,
            storage=row.storage,
            status=row.status,
            config=dict(row.config) if isinstance(row.config, Mapping) else row.config,
        )
        async with self.factory.lease_client(row.id, row.storage, row.config) as client:
            yield client, snapshot

    @asynccontextmanager
    async def lease_file_client(self, config_id: int) -> AsyncIterator[FileClient | None]:
        async with self.lease_file_client_with_snapshot(config_id) as pair:
            yield None if pair is None else pair[0]

    async def verify_upload_config_locked(
        self, snapshot: FileConfigDO, *, public_file: bool
    ) -> None:
        current = await self.mapper.select_by_id_for_update(snapshot.id)
        if current is None or self.has_upload_target_changed(
            snapshot, current, public_file=public_file
        ):
            raise ServiceException(
                GlobalErrorCodeConstants.CONFLICT,
                msg="文件上传期间存储配置已变更或停用，请重试上传",
                message_key="infra.file.upload_config_changed",
            )

    async def get_file_client(self, config_id):
        row = (
            await self.mapper.select_by_master()
            if config_id == 0
            else await self.mapper.select_by_id(config_id)
        )
        if row is None or row.status != StatusEnum.ENABLE.code:
            return None
        return await self.factory.get_or_create_client(row.id, row.storage, row.config)

    async def get_master_file_client(self):
        return await self.get_file_client(0)

    async def _require(self, identifier: int) -> FileConfigDO:
        row = await self.mapper.select_by_id(identifier)
        if row is None:
            raise ServiceException(ErrorCodeConstants.FILE_CONFIG_DATA_NOT_EXISTS)
        return row
