"""文件配置隔离、认证材料重验、精确登记与对象一致回归测试。"""

from __future__ import annotations

import asyncio
import importlib.util
import inspect
import io
import stat
from contextlib import asynccontextmanager, nullcontext
from datetime import UTC, datetime
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import AsyncMock, Mock

import asyncssh
import pytest
from botocore.exceptions import ClientError
from fastapi import FastAPI
from fastapi.exceptions import RequestValidationError
from httpx import ASGITransport, AsyncClient
from pydantic import ValidationError
from sqlalchemy import MetaData, create_engine, event
from sqlalchemy.orm import Session

from framework.common.exception import (
    ConfigurationException,
    GlobalErrorCodeConstants,
    IllegalArgumentException,
    ServiceException,
)
from framework.starter_database.ddl.ddl_dialects import DdlDialects
from framework.starter_database.ddl.ddl_exporter import DdlExporter
from framework.starter_database.definitions.constants.database_error_codes import DatabaseErrorCodes
from framework.starter_database.exception.database_exception import DatabaseException
from framework.starter_database.exception.transaction_outcome import TransactionOutcome
from framework.starter_database.transaction.transaction_manager import TransactionManager
from framework.starter_di.public import ApplicationContext
from framework.starter_web.exception.error_log_recorder import ErrorLogRecorder
from framework.starter_web.exception.global_exception_handler import GlobalExceptionHandler
from module_infra.api.file.file_api_impl import FileApiImpl
from module_infra.config.file_storage_settings import FileStorageSettings
from module_infra.controller.admin.file.file_config_controller import (
    FileConfigController,
    file_config_controller,
)
from module_infra.controller.admin.file.vo.config.file_config_save_req_vo import (
    FileConfigSaveReqVO,
)
from module_infra.dal.dataobject.file.file_config_do import FileConfigDO
from module_infra.dal.dataobject.file.file_content_do import FileContentDO
from module_infra.dal.dataobject.file.file_do import FileDO
from module_infra.dal.mapper.file.file_content_mapper import FileContentMapper
from module_infra.dal.mapper.file.file_mapper import FileMapper
from module_infra.definitions.constants.error_code_constants import ErrorCodeConstants
from module_infra.definitions.enums.file.file_upload_usage_enum import FileUploadUsageEnum
from module_infra.definitions.enums.file.file_visibility_enum import FileVisibilityEnum
from module_infra.framework.file.core.client.abstract_file_client import AbstractFileClient
from module_infra.framework.file.core.client.db.db_file_client import DBFileClient
from module_infra.framework.file.core.client.db.db_file_client_config import DBFileClientConfig
from module_infra.framework.file.core.client.file_client import FileClient
from module_infra.framework.file.core.client.ftp.ftp_file_client import FtpFileClient
from module_infra.framework.file.core.client.ftp.ftp_file_client_config import FtpFileClientConfig
from module_infra.framework.file.core.client.local.local_file_client import LocalFileClient
from module_infra.framework.file.core.client.local.local_file_client_config import (
    LocalFileClientConfig,
)
from module_infra.framework.file.core.client.s3.aliyun.aliyun_oss_helper import AliyunOssHelper
from module_infra.framework.file.core.client.s3.hwclouds.huawei_obs_helper import HuaweiObsHelper
from module_infra.framework.file.core.client.s3.myqcloud.tencent_cos_helper import TencentCosHelper
from module_infra.framework.file.core.client.s3.s3_file_client import S3FileClient
from module_infra.framework.file.core.client.s3.s3_file_client_config import S3FileClientConfig
from module_infra.framework.file.core.client.s3.standard_s3_helper import StandardS3Helper
from module_infra.framework.file.core.client.s3.volces.volcano_tos_helper import VolcanoTosHelper
from module_infra.framework.file.core.client.sftp.sftp_file_client import SftpFileClient
from module_infra.framework.file.core.client.sftp.sftp_file_client_config import (
    SftpFileClientConfig,
)
from module_infra.framework.file.core.enums.file_storage_enum import FileStorageEnum
from module_infra.service.file.file_config_service_impl import FileConfigServiceImpl
from module_infra.service.file.file_service_impl import FileServiceImpl

pytestmark = pytest.mark.unit


def _utc_now() -> datetime:
    return datetime.now(UTC).replace(tzinfo=None)


def _valid_known_hosts(host: str = "sftp.example.test") -> str:
    key = asyncssh.generate_private_key("ssh-ed25519")
    public_key = key.export_public_key().decode("ascii").strip()
    return f"{host} {public_key}\n"


def _create_nocase_sqlite_engine():
    """构造带大小写不敏感且忽略尾空格比较规则的 SQLite 引擎，模拟 MySQL utf8mb4_unicode_ci。"""
    engine = create_engine("sqlite://")

    @event.listens_for(engine, "connect")
    def _register_collation(dbapi_connection, _connection_record):
        def _pad_nocase(left: str, right: str) -> int:
            lhs = left.rstrip(" ").lower()
            rhs = right.rstrip(" ").lower()
            return (lhs > rhs) - (lhs < rhs)

        dbapi_connection.create_collation("PAD_NOCASE", _pad_nocase)

    with engine.begin() as conn:
        conn.exec_driver_sql(
            """
            CREATE TABLE infra_file_config (
                id INTEGER PRIMARY KEY,
                name VARCHAR(100) NOT NULL,
                storage INTEGER NOT NULL,
                remark TEXT,
                status SMALLINT NOT NULL DEFAULT 1,
                master BOOLEAN NOT NULL DEFAULT 0,
                config JSON NOT NULL,
                master_active SMALLINT,
                creator VARCHAR(64) NOT NULL DEFAULT '',
                create_time DATETIME NOT NULL,
                updater VARCHAR(64) NOT NULL DEFAULT '',
                update_time DATETIME NOT NULL,
                deleted BOOLEAN NOT NULL DEFAULT 0
            )
            """
        )
        conn.exec_driver_sql(
            """
            CREATE TABLE infra_file (
                id INTEGER PRIMARY KEY,
                config_id BIGINT NOT NULL,
                name VARCHAR(255) NOT NULL,
                original_name VARCHAR(255) NOT NULL,
                path VARCHAR(255) NOT NULL,
                storage_path VARCHAR(1000) COLLATE PAD_NOCASE NOT NULL,
                url VARCHAR(255) COLLATE PAD_NOCASE NOT NULL,
                visibility VARCHAR(16) NOT NULL,
                type VARCHAR(255) NOT NULL,
                size INTEGER NOT NULL,
                hash VARCHAR(64),
                file_metadata JSON,
                creator VARCHAR(64) NOT NULL DEFAULT '',
                create_time DATETIME NOT NULL,
                updater VARCHAR(64) NOT NULL DEFAULT '',
                update_time DATETIME NOT NULL,
                deleted BOOLEAN NOT NULL DEFAULT 0
            )
            """
        )
        conn.exec_driver_sql(
            """
            CREATE TABLE infra_file_content (
                id INTEGER PRIMARY KEY,
                config_id BIGINT NOT NULL,
                path VARCHAR(255) COLLATE PAD_NOCASE NOT NULL,
                content BLOB NOT NULL,
                active_key SMALLINT,
                creator VARCHAR(64) NOT NULL DEFAULT '',
                create_time DATETIME NOT NULL,
                updater VARCHAR(64) NOT NULL DEFAULT '',
                update_time DATETIME NOT NULL,
                deleted BOOLEAN NOT NULL DEFAULT 0
            )
            """
        )
    return engine


class _FakeCaseSensitiveS3Backend:
    """大小写敏感且支持 IfNoneMatch 条件写入的内存 S3 替身。"""

    def __init__(self, *, support_if_none_match: bool = True):
        self.objects: dict[str, tuple[bytes, str, str]] = {}
        self.support_if_none_match = support_if_none_match
        self.multipart_uploads: dict[str, tuple[str, str, dict[int, bytes]]] = {}
        self.aborted_uploads: list[str] = []
        self.put_calls: list[dict] = []
        self.delete_calls: list[str] = []
        self._etag_seq = 0
        self.before_put_hook = None

    def _next_etag(self) -> str:
        self._etag_seq += 1
        return f'"etag-{self._etag_seq}"'

    def seed(self, key: str, body: bytes, content_type: str = "application/octet-stream") -> None:
        self.objects[key] = (body, content_type, self._next_etag())

    def head_object(self, *, Bucket: str, Key: str):
        if Key not in self.objects:
            raise ClientError(
                {
                    "Error": {"Code": "404", "Message": "Not Found"},
                    "ResponseMetadata": {"HTTPStatusCode": 404},
                },
                "HeadObject",
            )
        body, content_type, etag = self.objects[Key]
        return {"ContentLength": len(body), "ContentType": content_type, "ETag": etag}

    def get_object(self, *, Bucket: str, Key: str, IfMatch: str | None = None):
        if Key not in self.objects:
            raise ClientError(
                {
                    "Error": {"Code": "NoSuchKey", "Message": "Not Found"},
                    "ResponseMetadata": {"HTTPStatusCode": 404},
                },
                "GetObject",
            )
        body, content_type, etag = self.objects[Key]
        if IfMatch is not None and IfMatch != etag:
            raise ClientError(
                {
                    "Error": {"Code": "PreconditionFailed", "Message": "Mismatch"},
                    "ResponseMetadata": {"HTTPStatusCode": 412},
                },
                "GetObject",
            )
        return {"Body": io.BytesIO(body), "ContentType": content_type, "ETag": etag}

    def put_object(
        self,
        *,
        Bucket: str,
        Key: str,
        Body: bytes,
        ContentType: str = "application/octet-stream",
        ContentLength: int | None = None,
        IfNoneMatch: str | None = None,
    ):
        self.put_calls.append({"Bucket": Bucket, "Key": Key, "IfNoneMatch": IfNoneMatch})
        if self.before_put_hook is not None:
            self.before_put_hook(Key)
        if IfNoneMatch is not None:
            if not self.support_if_none_match:
                raise ClientError(
                    {
                        "Error": {
                            "Code": "NotImplemented",
                            "Message": "Conditional write unsupported",
                        },
                        "ResponseMetadata": {"HTTPStatusCode": 501},
                    },
                    "PutObject",
                )
            if IfNoneMatch == "*" and Key in self.objects:
                raise ClientError(
                    {
                        "Error": {"Code": "PreconditionFailed", "Message": "Target exists"},
                        "ResponseMetadata": {"HTTPStatusCode": 412},
                    },
                    "PutObject",
                )
        etag = self._next_etag()
        self.objects[Key] = (Body, ContentType, etag)
        return {"ETag": etag}

    def delete_object(self, *, Bucket: str, Key: str):
        self.delete_calls.append(Key)
        self.objects.pop(Key, None)
        return {}

    def list_objects_v2(
        self, *, Bucket: str, Prefix: str = "", Delimiter: str = "", MaxKeys: int = 1000
    ):
        matched = sorted(k for k in self.objects if k.startswith(Prefix))
        contents = []
        common_prefixes: set[str] = set()
        for key in matched:
            rel = key[len(Prefix) :]
            if Delimiter and Delimiter in rel:
                common_prefixes.add(Prefix + rel.split(Delimiter, 1)[0] + Delimiter)
            else:
                body, _, _ = self.objects[key]
                contents.append({"Key": key, "Size": len(body), "LastModified": datetime.now(UTC)})
        return {
            "Contents": contents,
            "CommonPrefixes": [{"Prefix": p} for p in sorted(common_prefixes)],
            "IsTruncated": False,
        }

    def create_multipart_upload(
        self, *, Bucket: str, Key: str, ContentType: str = "application/octet-stream"
    ):
        upload_id = f"mpu-{len(self.multipart_uploads) + 1}"
        self.multipart_uploads[upload_id] = (Key, ContentType, {})
        return {"UploadId": upload_id}

    def upload_part_copy(
        self,
        *,
        Bucket: str,
        Key: str,
        UploadId: str,
        PartNumber: int,
        CopySource: dict,
        CopySourceRange: str,
        CopySourceIfMatch: str | None = None,
    ):
        src_body, _, src_etag = self.objects[CopySource["Key"]]
        if CopySourceIfMatch is not None and CopySourceIfMatch != src_etag:
            raise ClientError(
                {
                    "Error": {"Code": "PreconditionFailed", "Message": "Source changed"},
                    "ResponseMetadata": {"HTTPStatusCode": 412},
                },
                "UploadPartCopy",
            )
        start_s, end_s = CopySourceRange.removeprefix("bytes=").split("-", 1)
        chunk = src_body[int(start_s) : int(end_s) + 1]
        self.multipart_uploads[UploadId][2][PartNumber] = chunk
        return {"CopyPartResult": {"ETag": self._next_etag()}}

    def complete_multipart_upload(
        self,
        *,
        Bucket: str,
        Key: str,
        UploadId: str,
        MultipartUpload: dict,
        IfNoneMatch: str | None = None,
    ):
        if IfNoneMatch is not None:
            if not self.support_if_none_match:
                raise ClientError(
                    {
                        "Error": {
                            "Code": "NotImplemented",
                            "Message": "Conditional write unsupported",
                        },
                        "ResponseMetadata": {"HTTPStatusCode": 501},
                    },
                    "CompleteMultipartUpload",
                )
            if IfNoneMatch == "*" and Key in self.objects:
                raise ClientError(
                    {
                        "Error": {"Code": "PreconditionFailed", "Message": "Target exists"},
                        "ResponseMetadata": {"HTTPStatusCode": 412},
                    },
                    "CompleteMultipartUpload",
                )
        _, content_type, parts = self.multipart_uploads.pop(UploadId)
        assembled = b"".join(parts[item["PartNumber"]] for item in MultipartUpload["Parts"])
        etag = self._next_etag()
        self.objects[Key] = (assembled, content_type, etag)
        return {"ETag": etag}

    def abort_multipart_upload(self, *, Bucket: str, Key: str, UploadId: str):
        self.aborted_uploads.append(UploadId)
        self.multipart_uploads.pop(UploadId, None)
        return {}


class _VersionedS3(_FakeCaseSensitiveS3Backend):
    def __init__(self, *, support_if_none_match=True, return_target_version=True):
        super().__init__(support_if_none_match=support_if_none_match)
        self.return_target_version = return_target_version
        self.versions = {}
        self.removed = []
        self.source_versions = []

    def seed(self, key, body, content_type="application/octet-stream"):
        super().seed(key, body, content_type)
        self.versions[key] = str(self._etag_seq)

    def head_object(self, *, Bucket, Key):
        return dict(super().head_object(Bucket=Bucket, Key=Key), VersionId=self.versions[Key])

    def get_object(self, *, Bucket, Key, VersionId=None, **kwargs):
        self.source_versions.append(VersionId)
        return super().get_object(Bucket=Bucket, Key=Key, **kwargs)

    def put_object(self, **kwargs):
        response = super().put_object(**kwargs)
        key = kwargs["Key"]
        self.versions[key] = str(self._etag_seq)
        if self.return_target_version:
            response["VersionId"] = self.versions[key]
        return response

    def delete_object(self, *, Bucket, Key, VersionId=None):
        self.removed.append((Key, VersionId))
        if VersionId is None or VersionId == self.versions[Key]:
            return super().delete_object(Bucket=Bucket, Key=Key)
        return {}


def _make_config_service(
    monkeypatch,
    *,
    allowed_root: Path,
    existing_configs: list[FileConfigDO] | None = None,
    file_count: int = 0,
    public_count: int = 0,
):
    @asynccontextmanager
    async def transaction(**kwargs):
        yield SimpleNamespace(execute=AsyncMock())

    database = SimpleNamespace(transaction=transaction, after_commit=lambda *a, **kw: None)
    monkeypatch.setattr(ApplicationContext, "lookup", lambda _: database)
    rows = list(existing_configs or [])
    by_id = {row.id: row for row in rows}
    service = FileConfigServiceImpl()
    service.database = database
    service.storage_settings = FileStorageSettings(local_root_dir=str(allowed_root))
    service.mapper = SimpleNamespace(
        insert=AsyncMock(side_effect=lambda row: setattr(row, "id", 900)),
        update_by_id=AsyncMock(),
        select_by_id=AsyncMock(side_effect=lambda cid: by_id.get(cid)),
        select_all_for_update=AsyncMock(return_value=rows),
    )
    service.files = SimpleNamespace(
        select_count_by_config_id=AsyncMock(return_value=file_count),
        select_public_count_by_config_id=AsyncMock(return_value=public_count),
    )
    service.factory = SimpleNamespace(evict=AsyncMock())
    return service


# ---------------------------------------------------------------------------
# 1. 精确键、大小写与等价键隔离（含大小写不敏感排序规则数据库）
# ---------------------------------------------------------------------------


async def test_public_read_rejects_case_and_equivalent_key_variants_on_ci_database():
    """大小写不敏感且忽略尾空格的数据库中，公开读取须逐字符核对登记键，异拼写与等价键零存储读取。"""
    engine = _create_nocase_sqlite_engine()
    now = _utc_now()
    with Session(engine) as session:
        session.add(
            FileConfigDO(id=7, name="s3", storage=20, config={}, create_time=now, update_time=now)
        )
        session.add_all(
            [
                FileDO(
                    id=1,
                    config_id=7,
                    name="Public.png",
                    original_name="Public.png",
                    path="Public.png",
                    storage_path="docs/Public.png",
                    url="https://files.example.test/admin-api/infra/file/7/get/docs/Public.png",
                    visibility=FileVisibilityEnum.PUBLIC.code,
                    type="image/png",
                    size=6,
                    create_time=now,
                    update_time=now,
                ),
                FileDO(
                    id=2,
                    config_id=7,
                    name="Secret.png",
                    original_name="Secret.png",
                    path="Secret.png",
                    storage_path="docs/secret.png",
                    url="/admin-api/infra/file/private/7/docs/secret.png",
                    visibility=FileVisibilityEnum.PRIVATE.code,
                    type="image/png",
                    size=6,
                    create_time=now,
                    update_time=now,
                ),
                FileDO(
                    id=3,
                    config_id=7,
                    name="SecretUpper.png",
                    original_name="SecretUpper.png",
                    path="SecretUpper.png",
                    storage_path="docs/SECRET.png",
                    url="https://files.example.test/admin-api/infra/file/7/get/docs/SECRET.png",
                    visibility=FileVisibilityEnum.PUBLIC.code,
                    type="image/png",
                    size=6,
                    create_time=now,
                    update_time=now,
                ),
            ]
        )
        session.commit()

    storage_objects = {
        "docs/Public.png": b"PUBLIC",
        "docs/public.png": b"UNREGISTERED_SECRET",
        "docs/Public.png ": b"TRAILING_SPACE_SECRET",
        "docs/secret.png": b"PRIVATE_BYTES",
        "docs/SECRET.png": b"UPPER_PUBLIC",
    }
    read_keys: list[str] = []

    async def fake_get_content(key: str) -> bytes:
        read_keys.append(key)
        if key not in storage_objects:
            raise FileNotFoundError(key)
        return storage_objects[key]

    mapper = FileMapper()
    service = FileServiceImpl()
    service.file_mapper = mapper

    @asynccontextmanager
    async def _lease_client(_config_id: int):
        yield SimpleNamespace(get_content=fake_get_content)

    service.file_config_service = SimpleNamespace(lease_file_client=_lease_client)

    try:
        with Session(engine) as session:
            mapper.read = AsyncMock(side_effect=session.execute)

            # 1) 异大小写未登记对象：禁止读取
            assert await service.find_file(7, "docs/public.png", public_only=True) is None
            # 2) 尾空格等价键：禁止读取
            assert await service.find_file(7, "docs/Public.png ", public_only=True) is None
            # 3) 双斜杠等价键：禁止读取
            assert await service.find_file(7, "docs//Public.png", public_only=True) is None
            # 4) 同名异大小写私有记录：即使大写版本公开，小写私有记录仍拒绝匿名读
            assert await service.find_file(7, "docs/secret.png", public_only=True) is None
            assert read_keys == []

            # 5) 原精确公开键：正常读取已核准行内容和 MIME
            exact = await service.find_file(7, "docs/Public.png", public_only=True)
            assert exact is not None
            assert exact.content == b"PUBLIC"
            assert exact.type == "image/png"
            assert read_keys == ["docs/Public.png"]

            # 6) 大小写并存的精确公开键：不受同名私有行干扰
            upper = await service.find_file(7, "docs/SECRET.png", public_only=True)
            assert upper is not None and upper.content == b"UPPER_PUBLIC"
    finally:
        engine.dispose()


async def test_duplicate_exact_registration_raises_conflict_and_prefix_query_is_case_exact():
    """同键重复有效登记显式报冲突；前缀查询在大小写不敏感库中仅返回精确前缀匹配。"""
    engine = _create_nocase_sqlite_engine()
    now = _utc_now()
    with Session(engine) as session:
        session.add(
            FileConfigDO(
                id=7, name="local", storage=10, config={}, create_time=now, update_time=now
            )
        )
        session.add_all(
            [
                FileDO(
                    id=1,
                    config_id=7,
                    name="dup.txt",
                    original_name="dup.txt",
                    path="dup.txt",
                    storage_path="dup.txt",
                    url="https://files.example.test/admin-api/infra/file/7/get/dup.txt",
                    visibility=FileVisibilityEnum.PUBLIC.code,
                    type="text/plain",
                    size=1,
                    create_time=now,
                    update_time=now,
                ),
                FileDO(
                    id=2,
                    config_id=7,
                    name="dup.txt",
                    original_name="dup.txt",
                    path="dup.txt",
                    storage_path="dup.txt",
                    url="https://files.example.test/admin-api/infra/file/7/get/dup.txt",
                    visibility=FileVisibilityEnum.PUBLIC.code,
                    type="text/plain",
                    size=1,
                    create_time=now,
                    update_time=now,
                ),
                FileDO(
                    id=3,
                    config_id=7,
                    name="a.txt",
                    original_name="a.txt",
                    path="a.txt",
                    storage_path="Docs/a.txt",
                    url="https://files.example.test/admin-api/infra/file/7/get/Docs/a.txt",
                    visibility=FileVisibilityEnum.PUBLIC.code,
                    type="text/plain",
                    size=1,
                    create_time=now,
                    update_time=now,
                ),
                FileDO(
                    id=4,
                    config_id=7,
                    name="b.txt",
                    original_name="b.txt",
                    path="b.txt",
                    storage_path="docs/b.txt",
                    url="https://files.example.test/admin-api/infra/file/7/get/docs/b.txt",
                    visibility=FileVisibilityEnum.PUBLIC.code,
                    type="text/plain",
                    size=1,
                    create_time=now,
                    update_time=now,
                ),
            ]
        )
        session.commit()

    mapper = FileMapper()
    try:
        with Session(engine) as session:
            mapper.read = AsyncMock(side_effect=session.execute)
            with pytest.raises(ServiceException) as conflict:
                await mapper.select_by_storage_path(7, "dup.txt")
            assert conflict.value.error_code is GlobalErrorCodeConstants.CONFLICT

            prefixed = await mapper.select_by_config_and_prefix(7, "Docs/")
            assert [row.storage_path for row in prefixed] == ["Docs/a.txt"]
    finally:
        engine.dispose()


async def test_file_mapper_count_rejects_missing_or_null_scalar_result():
    """无分组 COUNT 缺失结果或返回 None 时立即报错，不伪装成 0。"""
    mapper = FileMapper()
    null_result = Mock()
    null_result.scalar_one.return_value = None
    mapper.read = AsyncMock(return_value=null_result)
    with pytest.raises((RuntimeError, ValueError)):
        await mapper.select_count_by_config_id(7)

    empty_result = Mock()
    empty_result.scalar_one.side_effect = RuntimeError("no row")
    mapper.read = AsyncMock(return_value=empty_result)
    with pytest.raises(RuntimeError):
        await mapper.select_count_by_config_id(7)


def test_file_models_export_case_sensitive_collation_for_mysql_family_and_compile_all_dialects():
    """FileDO/FileContentDO 在 MySQL 系方言导出 utf8mb4_bin，七种方言均正常编译。"""
    metadata = MetaData()
    FileConfigDO.__table__.to_metadata(metadata)
    FileDO.__table__.to_metadata(metadata)
    FileContentDO.__table__.to_metadata(metadata)
    for dialect in DdlDialects.names():
        script = DdlExporter(metadata, dialect).export(title="file-models")
        if dialect in ("mysql", "tidb", "oceanbase"):
            assert "storage_path VARCHAR(1000) COLLATE utf8mb4_bin" in script, dialect
            assert "url VARCHAR(255) COLLATE utf8mb4_bin" in script, dialect
            assert "path VARCHAR(255) COLLATE utf8mb4_bin" in script, dialect
        else:
            assert "infra_file" in script and "infra_file_content" in script


def test_abstract_file_client_key_rejects_double_slash_equivalent_keys():
    """等价双斜杠路径被存储键边界拒绝。"""
    for bad in ("docs//a.txt", "docs///", "a//b/c.txt"):
        with pytest.raises(ValueError, match="文件路径必须是存储根目录内的相对路径"):
            AbstractFileClient.key(bad)


# ---------------------------------------------------------------------------
# 2. 共用物理根隔离与无登记拒绝改删
# ---------------------------------------------------------------------------


async def test_config_rejects_overlapping_physical_roots_across_local_ftp_sftp_s3(
    monkeypatch, tmp_path
):
    """本地、FTP、SFTP、S3 均拒绝相同或父子重叠物理根，允许兄弟目录或不同桶。"""
    allowed_root = tmp_path / "allowed"
    root_a = allowed_root / "team_a"
    root_a.mkdir(parents=True)
    known_hosts = _valid_known_hosts("sftp.example.test")

    existing = [
        FileConfigDO(
            id=1,
            name="local-a",
            storage=FileStorageEnum.LOCAL.code,
            config={"base_path": str(root_a), "domain": "https://files.example.test"},
        ),
        FileConfigDO(
            id=2,
            name="sftp-a",
            storage=FileStorageEnum.SFTP.code,
            config={
                "base_path": "/srv/files",
                "domain": "https://files.example.test",
                "host": "sftp.example.test",
                "port": 22,
                "username": "u",
                "password": "p",
                "known_hosts": known_hosts,
            },
        ),
        FileConfigDO(
            id=3,
            name="s3-a",
            storage=FileStorageEnum.S3.code,
            config={
                "endpoint": "https://s3.us-east-1.amazonaws.com",
                "bucket": "shared-bucket",
                "access_key": "ak",
                "access_secret": "sk",
                "region": "us-east-1",
                "domain": "https://cdn.example.test",
                "enable_path_style_access": False,
            },
        ),
    ]
    service = _make_config_service(
        monkeypatch, allowed_root=allowed_root, existing_configs=existing
    )

    # 本地：同路径、子路径、父路径均拒绝
    for overlapping_local in (str(root_a), str(root_a / "child"), str(allowed_root)):
        with pytest.raises(ServiceException) as caught:
            await FileConfigServiceImpl.create_file_config.__wrapped__(
                service,
                FileConfigSaveReqVO(
                    name="dup-local",
                    storage=FileStorageEnum.LOCAL.code,
                    config={"basePath": overlapping_local, "domain": "https://files.example.test"},
                ),
            )
        assert caught.value.error_code is GlobalErrorCodeConstants.CONFLICT, overlapping_local

    # 本地兄弟目录允许
    await FileConfigServiceImpl.create_file_config.__wrapped__(
        service,
        FileConfigSaveReqVO(
            name="sibling-local",
            storage=FileStorageEnum.LOCAL.code,
            config={
                "basePath": str(allowed_root / "team_a_extra"),
                "domain": "https://files.example.test",
            },
        ),
    )

    # SFTP：同主机端口且父子目录重叠拒绝
    for bad_sftp_path in ("/srv/files", "/srv/files/sub", "/srv"):
        with pytest.raises(ServiceException) as caught:
            await FileConfigServiceImpl.create_file_config.__wrapped__(
                service,
                FileConfigSaveReqVO(
                    name="dup-sftp",
                    storage=FileStorageEnum.SFTP.code,
                    config={
                        "basePath": bad_sftp_path,
                        "domain": "https://files.example.test",
                        "host": "SFTP.EXAMPLE.TEST",
                        "port": 22,
                        "username": "u2",
                        "password": "p2",
                        "knownHosts": known_hosts,
                    },
                ),
            )
        assert caught.value.error_code is GlobalErrorCodeConstants.CONFLICT, bad_sftp_path

    # S3：同规范端点同桶拒绝
    with pytest.raises(ServiceException) as caught:
        await FileConfigServiceImpl.create_file_config.__wrapped__(
            service,
            FileConfigSaveReqVO(
                name="dup-s3",
                storage=FileStorageEnum.S3.code,
                config={
                    "endpoint": "s3.us-east-1.amazonaws.com",
                    "bucket": "shared-bucket",
                    "accessKey": "ak2",
                    "accessSecret": "sk2",
                    "region": "us-east-1",
                },
            ),
        )
    assert caught.value.error_code is GlobalErrorCodeConstants.CONFLICT


async def test_unregistered_file_batch_and_directory_mutations_are_rejected_with_zero_side_effects(
    tmp_path,
):
    """未登记单文件、含未登记对象的目录、空目录、混合批次删除与重命名均预检拒绝且零物理/库改动。"""
    base_dir = tmp_path / "root"
    base_dir.mkdir()
    local_client = LocalFileClient(
        7, LocalFileClientConfig(base_path=str(base_dir), domain="https://files.example.test")
    )
    await local_client.init()
    await local_client.upload("registered.txt", b"REG", "text/plain")
    await local_client.upload("orphan.txt", b"ORPHAN", "text/plain")
    await local_client.upload("mix/reg.txt", b"MIX_REG", "text/plain")
    await local_client.upload("mix/unreg.txt", b"MIX_UNREG", "text/plain")
    await local_client.upload("empty_dir/", b"", None)

    reg_rows = {
        "registered.txt": FileDO(
            id=11,
            config_id=7,
            name="registered.txt",
            original_name="registered.txt",
            path="registered.txt",
            storage_path="registered.txt",
            url="https://files.example.test/admin-api/infra/file/7/get/registered.txt",
            visibility=FileVisibilityEnum.PUBLIC.code,
            type="text/plain",
            size=3,
        ),
        "mix/reg.txt": FileDO(
            id=12,
            config_id=7,
            name="reg.txt",
            original_name="reg.txt",
            path="reg.txt",
            storage_path="mix/reg.txt",
            url="https://files.example.test/admin-api/infra/file/7/get/mix/reg.txt",
            visibility=FileVisibilityEnum.PUBLIC.code,
            type="text/plain",
            size=7,
        ),
    }

    lock_result = Mock()
    lock_result.scalar_one_or_none.return_value = 7

    @asynccontextmanager
    async def transaction(**kwargs):
        yield SimpleNamespace(execute=AsyncMock(return_value=lock_result))

    mapper = SimpleNamespace(
        select_by_storage_path=AsyncMock(
            side_effect=lambda cid, key: reg_rows.get(key) if cid == 7 else None
        ),
        select_by_config_and_prefix=AsyncMock(
            side_effect=lambda cid, pfx: [
                r for k, r in reg_rows.items() if cid == 7 and k.startswith(pfx)
            ]
        ),
        delete_by_id=AsyncMock(),
        update_by_id=AsyncMock(),
    )
    service = FileServiceImpl()
    service.file_mapper = mapper

    @asynccontextmanager
    async def _lease_local(_config_id: int):
        yield local_client

    service.file_config_service = SimpleNamespace(lease_file_client=_lease_local)
    service.database = SimpleNamespace(transaction=transaction, in_transaction=lambda: False)

    # 1) 单文件未登记拒绝删/改
    with pytest.raises(ServiceException) as exc:
        await service.delete_by_key(7, "orphan.txt")
    assert exc.value.error_code is ErrorCodeConstants.FILE_NOT_EXISTS
    with pytest.raises(ServiceException) as exc:
        await service.rename_object(7, "orphan.txt", "renamed.txt")
    assert exc.value.error_code is ErrorCodeConstants.FILE_NOT_EXISTS

    # 2) 混合批次含未登记项：连已登记项也不得被删
    with pytest.raises(ServiceException) as exc:
        await service.delete_by_keys(7, ["registered.txt", "orphan.txt"])
    assert exc.value.error_code is ErrorCodeConstants.FILE_NOT_EXISTS

    # 3) 含未登记对象的目录拒绝删/改
    with pytest.raises(ServiceException) as exc:
        await service.delete_by_key(7, "mix/")
    assert exc.value.error_code is ErrorCodeConstants.FILE_NOT_EXISTS
    with pytest.raises(ServiceException) as exc:
        await service.rename_object(7, "mix/", "moved_mix")
    assert exc.value.error_code is ErrorCodeConstants.FILE_NOT_EXISTS

    # 4) 无登记对象的空目录拒绝删/改
    with pytest.raises(ServiceException) as exc:
        await service.delete_by_key(7, "empty_dir/")
    assert exc.value.error_code is ErrorCodeConstants.FILE_NOT_EXISTS

    # 全部物理对象和数据库均零变动
    mapper.delete_by_id.assert_not_awaited()
    mapper.update_by_id.assert_not_awaited()
    assert await local_client.get_content("registered.txt") == b"REG"
    assert await local_client.get_content("orphan.txt") == b"ORPHAN"
    assert await local_client.get_content("mix/reg.txt") == b"MIX_REG"
    assert await local_client.get_content("mix/unreg.txt") == b"MIX_UNREG"


# ---------------------------------------------------------------------------
# 3. 提交边界与失败可恢复性
# ---------------------------------------------------------------------------


async def test_external_delete_and_rename_preserve_source_on_db_rollback_and_unknown_commit(
    tmp_path,
):
    """外部存储删除与改名在登记回滚或提交结果未知时保留源对象可恢复。"""
    base_dir = tmp_path / "storage"
    base_dir.mkdir()
    local_client = LocalFileClient(
        7, LocalFileClientConfig(base_path=str(base_dir), domain="https://files.example.test")
    )
    await local_client.init()
    await local_client.upload("keep.txt", b"ORIGINAL_BYTES", "text/plain")

    def _make_row() -> FileDO:
        return FileDO(
            id=21,
            config_id=7,
            name="keep.txt",
            original_name="keep.txt",
            path="keep.txt",
            storage_path="keep.txt",
            url="https://files.example.test/admin-api/infra/file/7/get/keep.txt",
            visibility=FileVisibilityEnum.PUBLIC.code,
            type="text/plain",
            size=14,
        )

    lock_result = Mock()
    lock_result.scalar_one_or_none.return_value = 7

    # 场景 A：删除时 DB 失败 -> 物理源完好
    @asynccontextmanager
    async def rollback_tx(**kwargs):
        yield SimpleNamespace(execute=AsyncMock(return_value=lock_result))
        raise DatabaseException(
            DatabaseErrorCodes.DEADLOCK, msg="db commit rolled back"
        ).set_outcome(TransactionOutcome.ROLLED_BACK)

    service = FileServiceImpl()

    @asynccontextmanager
    async def _lease_local(_config_id: int):
        yield local_client

    service.file_config_service = SimpleNamespace(lease_file_client=_lease_local)
    service.file_mapper = SimpleNamespace(
        select_by_id=AsyncMock(side_effect=lambda _fid: _make_row()),
        select_by_storage_path=AsyncMock(
            side_effect=lambda cid, key: _make_row() if key == "keep.txt" else None
        ),
        delete_by_id=AsyncMock(),
        update_by_id=AsyncMock(),
    )
    service.database = SimpleNamespace(transaction=rollback_tx, in_transaction=lambda: False)

    with pytest.raises(DatabaseException, match="db commit rolled back"):
        await service.delete_file(21)
    assert await local_client.get_content("keep.txt") == b"ORIGINAL_BYTES"

    # 场景 B：改名时 DB 确定回滚 -> 源保留且清理暂存目标
    with pytest.raises(DatabaseException, match="db commit rolled back"):
        await service.rename_object(7, "keep.txt", "rolled.txt")
    assert await local_client.get_content("keep.txt") == b"ORIGINAL_BYTES"
    assert not (base_dir / "rolled.txt").exists()

    # 场景 C：改名时 DB 提交 UNKNOWN -> 源与目标均保留供对账，不误删任一侧
    unknown_err = DatabaseException(
        DatabaseErrorCodes.STATEMENT_TIMEOUT,
        msg="commit unknown",
        context={"phase": "commit"},
    ).set_outcome(TransactionOutcome.UNKNOWN)

    @asynccontextmanager
    async def unknown_tx(**kwargs):
        yield SimpleNamespace(execute=AsyncMock(return_value=lock_result))
        raise unknown_err

    service.database = SimpleNamespace(transaction=unknown_tx, in_transaction=lambda: False)
    with pytest.raises(DatabaseException) as caught:
        await service.rename_object(7, "keep.txt", "unknown.txt")
    assert caught.value.outcome is TransactionOutcome.UNKNOWN
    assert await local_client.get_content("keep.txt") == b"ORIGINAL_BYTES"
    assert await local_client.get_content("unknown.txt") == b"ORIGINAL_BYTES"


async def test_rename_rejects_url_overflow_before_any_physical_copy(tmp_path):
    """改名后 URL 超过 255 字符上限时在物理复制前即拒绝。"""
    base_dir = tmp_path / "storage"
    base_dir.mkdir()
    local_client = LocalFileClient(
        7, LocalFileClientConfig(base_path=str(base_dir), domain="https://files.example.test")
    )
    await local_client.init()
    await local_client.upload("a.txt", b"DATA", "text/plain")

    row = FileDO(
        id=31,
        config_id=7,
        name="a.txt",
        original_name="a.txt",
        path="a.txt",
        storage_path="a.txt",
        url="https://files.example.test/admin-api/infra/file/7/get/a.txt",
        visibility=FileVisibilityEnum.PUBLIC.code,
        type="text/plain",
        size=4,
    )
    lock_result = Mock()
    lock_result.scalar_one_or_none.return_value = 7

    @asynccontextmanager
    async def ok_tx(**kwargs):
        yield SimpleNamespace(execute=AsyncMock(return_value=lock_result))

    service = FileServiceImpl()

    @asynccontextmanager
    async def _lease_local(_config_id: int):
        yield local_client

    service.file_config_service = SimpleNamespace(lease_file_client=_lease_local)
    service.file_mapper = SimpleNamespace(
        select_by_storage_path=AsyncMock(
            side_effect=lambda cid, key: row if key == "a.txt" else None
        ),
        update_by_id=AsyncMock(),
    )
    service.database = SimpleNamespace(transaction=ok_tx, in_transaction=lambda: False)

    too_long_name = "x" * 220 + ".txt"
    with pytest.raises(IllegalArgumentException):
        await service.rename_object(7, "a.txt", too_long_name)

    assert await local_client.get_content("a.txt") == b"DATA"
    assert not (base_dir / too_long_name).exists()
    service.file_mapper.update_by_id.assert_not_awaited()


async def test_directory_delete_preflights_deep_truncation_before_deleting_siblings():
    """深层子目录截断时，预检即失败，先前遍历的兄弟目录与文件零删除。"""
    deleted_keys: list[str] = []

    async def fake_list_objects(prefix: str = "", delimiter: str = "/"):
        if prefix == "root/":
            return {
                "files": [],
                "directories": [
                    {"prefix": "root/first/", "name": "first"},
                    {"prefix": "root/second/", "name": "second"},
                ],
                "isTruncated": False,
                "nextMarker": "",
            }
        if prefix == "root/first/":
            return {
                "files": [{"key": "root/first/a.txt", "name": "a.txt", "size": 1}],
                "directories": [],
                "isTruncated": False,
                "nextMarker": "",
            }
        return {
            "files": [{"key": "root/second/b.txt", "name": "b.txt", "size": 1}],
            "directories": [],
            "isTruncated": True,
            "nextMarker": "next-token",
        }

    storage = SimpleNamespace(
        list_objects=AsyncMock(side_effect=fake_list_objects),
        delete=AsyncMock(side_effect=lambda key: deleted_keys.append(key)),
    )
    lock_result = Mock()
    lock_result.scalar_one_or_none.return_value = 7

    @asynccontextmanager
    async def ok_tx(**kwargs):
        yield SimpleNamespace(execute=AsyncMock(return_value=lock_result))

    service = FileServiceImpl()

    @asynccontextmanager
    async def _lease_storage(_config_id: int):
        yield storage

    service.file_config_service = SimpleNamespace(lease_file_client=_lease_storage)
    service.file_mapper = SimpleNamespace(delete_by_id=AsyncMock())
    service.database = SimpleNamespace(transaction=ok_tx)

    with pytest.raises(ValueError, match="目录超过单次列举上限"):
        await service.delete_by_key(7, "root/")

    assert deleted_keys == []
    service.file_mapper.delete_by_id.assert_not_awaited()


# ---------------------------------------------------------------------------
# 4. S3 并发同目标排他占用与拒绝不支持条件写的后端
# ---------------------------------------------------------------------------


async def test_s3_concurrent_rename_to_same_target_allows_only_one_winner_and_keeps_loser():
    """同一配置下两个并发 S3 改名指向同一空闲目标：配置锁串行，仅一方成功，另一方源与登记均保留。"""
    backend = _VersionedS3()
    backend.seed("a.txt", b"ALPHA", "text/plain")
    backend.seed("b.txt", b"BRAVO", "text/plain")
    s3_client = S3FileClient(
        7,
        S3FileClientConfig(
            endpoint="https://s3.us-east-1.amazonaws.com",
            bucket="demo",
            access_key="ak",
            access_secret="sk",
            region="us-east-1",
            domain="https://cdn.example.test",
        ),
    )
    s3_client.domain = "https://cdn.example.test"
    s3_client.sync_client = backend

    rows = {
        1: FileDO(
            id=1,
            config_id=7,
            name="a.txt",
            original_name="a.txt",
            path="a.txt",
            storage_path="a.txt",
            url="https://cdn.example.test/a.txt",
            visibility=FileVisibilityEnum.PUBLIC.code,
            type="text/plain",
            size=5,
        ),
        2: FileDO(
            id=2,
            config_id=7,
            name="b.txt",
            original_name="b.txt",
            path="b.txt",
            storage_path="b.txt",
            url="https://cdn.example.test/b.txt",
            visibility=FileVisibilityEnum.PUBLIC.code,
            type="text/plain",
            size=5,
        ),
    }
    config_lock = asyncio.Lock()

    async def lock_execute(stmt):
        await asyncio.sleep(0.01)
        res = Mock()
        res.scalar_one_or_none.return_value = 7
        return res

    @asynccontextmanager
    async def locked_tx(**kwargs):
        async with config_lock:
            yield SimpleNamespace(execute=lock_execute)

    async def select_by_path(cid, key):
        matches = [r for r in rows.values() if r.config_id == cid and r.storage_path == key]
        return matches[0] if matches else None

    async def update_row(row):
        rows[row.id] = row

    service = FileServiceImpl()

    @asynccontextmanager
    async def _lease_s3(_config_id: int):
        yield s3_client

    service.file_config_service = SimpleNamespace(lease_file_client=_lease_s3)
    service.file_mapper = SimpleNamespace(
        select_by_storage_path=AsyncMock(side_effect=select_by_path),
        update_by_id=AsyncMock(side_effect=update_row),
    )
    service.database = SimpleNamespace(transaction=locked_tx, in_transaction=lambda: False)

    outcomes = await asyncio.gather(
        service.rename_object(7, "a.txt", "dest.txt"),
        service.rename_object(7, "b.txt", "dest.txt"),
        return_exceptions=True,
    )
    successes = [o for o in outcomes if o is None]
    errors = [o for o in outcomes if isinstance(o, FileExistsError)]
    assert len(successes) == 1
    assert len(errors) == 1
    assert "dest.txt" in backend.objects
    remaining_sources = [k for k in ("a.txt", "b.txt") if k in backend.objects]
    assert len(remaining_sources) == 1
    assert {r.storage_path for r in rows.values()} == {"dest.txt", remaining_sources[0]}
    assert any(
        call["Key"] == "dest.txt" and call["IfNoneMatch"] == "*" for call in backend.put_calls
    )


async def test_s3_external_concurrent_writer_is_blocked_by_if_none_match_and_unsupported_rejected():
    """外部写者并发抢占目标时 IfNoneMatch=* 拒绝覆盖且不删外部对象；不支持条件写的后端显式拒绝。"""
    backend = _VersionedS3()
    backend.seed("src.txt", b"OURS", "text/plain")
    backend.before_put_hook = lambda key: backend.seed(key, b"EXTERNAL", "text/plain")

    s3_client = S3FileClient(
        7,
        S3FileClientConfig(
            endpoint="https://s3.us-east-1.amazonaws.com",
            bucket="demo",
            access_key="ak",
            access_secret="sk",
            region="us-east-1",
            domain="https://cdn.example.test",
        ),
    )
    s3_client.domain = "https://cdn.example.test"
    s3_client.sync_client = backend

    with pytest.raises(FileExistsError):
        await s3_client.copy_if_absent("src.txt", "target.txt")
    assert backend.objects["target.txt"][0] == b"EXTERNAL"
    assert backend.objects["src.txt"][0] == b"OURS"

    # 不支持条件排他写入的后端直接拒绝，不得静默覆盖
    unsupported = _VersionedS3(support_if_none_match=False)
    unsupported.seed("src.txt", b"OURS", "text/plain")
    s3_client.sync_client = unsupported
    with pytest.raises(NotImplementedError):
        await s3_client.copy_if_absent("src.txt", "target.txt")
    assert "target.txt" not in unsupported.objects
    assert unsupported.objects["src.txt"][0] == b"OURS"


async def test_ftp_rename_is_rejected_because_exclusive_copy_cannot_be_guaranteed():
    """FTP 存储无法保证外部并发防覆盖，重命名入口显式拒绝。"""
    ftp_client = FtpFileClient(
        7,
        FtpFileClientConfig(
            base_path="/files",
            domain="https://files.example.test",
            host="ftp.example.test",
            port=21,
            username="u",
            password="p",
            mode="PASV",
        ),
    )
    service = FileServiceImpl()

    @asynccontextmanager
    async def _lease_ftp(_config_id: int):
        yield ftp_client

    service.database = SimpleNamespace(in_transaction=lambda: False)
    service.file_config_service = SimpleNamespace(lease_file_client=_lease_ftp)

    with pytest.raises(ServiceException) as caught:
        await service.rename_object(7, "a.txt", "b.txt")
    assert caught.value.error_code is GlobalErrorCodeConstants.NOT_IMPLEMENTED


# ---------------------------------------------------------------------------
# 5. 换目标/主体/信任须重供凭据，禁止遮罩与空值回填，损坏配置报错
# ---------------------------------------------------------------------------


def test_config_update_requires_new_credentials_when_receiver_principal_or_trust_changes():
    """更换接收端、认证主体或 SFTP known_hosts 禁止沿用旧敏感配置；同目标仅省略可沿用，空值与占位串不回填。"""
    old_s3 = {
        "endpoint": "s3.us-east-1.amazonaws.com",
        "bucket": "bucket-a",
        "access_key": "ak-old",
        "access_secret": "sk-old",
        "region": "us-east-1",
        "domain": "https://files.example.test",
        "enable_path_style_access": False,
    }
    # 1) 换 endpoint / bucket / region 均禁止沿用旧凭据
    for changed_field, changed_value in (
        ("endpoint", "evil.example.test"),
        ("bucket", "bucket-b"),
        ("region", "ap-southeast-1"),
    ):
        payload = {
            "endpoint": old_s3["endpoint"],
            "bucket": old_s3["bucket"],
            "region": old_s3["region"],
            "domain": old_s3["domain"],
            changed_field: changed_value,
        }
        with pytest.raises(RequestValidationError):
            FileConfigServiceImpl._config(FileStorageEnum.S3.code, payload, old_s3)

    # 2) 同目标但换认证主体 accessKey 且省略 accessSecret -> 拒绝沿用旧 accessSecret
    with pytest.raises(RequestValidationError):
        FileConfigServiceImpl._config(
            FileStorageEnum.S3.code,
            {
                "endpoint": old_s3["endpoint"],
                "bucket": old_s3["bucket"],
                "region": old_s3["region"],
                "accessKey": "ak-new",
            },
            old_s3,
        )

    # 3) 同目标显式传 None 或空串 -> 拒绝，不回填旧值
    for empty_secret in (None, "", "   "):
        with pytest.raises(RequestValidationError):
            FileConfigServiceImpl._config(
                FileStorageEnum.S3.code,
                {
                    "endpoint": old_s3["endpoint"],
                    "bucket": old_s3["bucket"],
                    "region": old_s3["region"],
                    "accessSecret": empty_secret,
                },
                old_s3,
            )

    # 4) 同目标传旧占位串不再被当作沿用旧密文协议
    for placeholder in ("******", "[REDACTED]"):
        result = FileConfigServiceImpl._config(
            FileStorageEnum.S3.code,
            {
                "endpoint": old_s3["endpoint"],
                "bucket": old_s3["bucket"],
                "region": old_s3["region"],
                "accessSecret": placeholder,
            },
            old_s3,
        )
        assert result["access_secret"] != "sk-old"

    # 5) SFTP 换主机、端口、用户名或 known_hosts 均拒绝沿用旧密码
    kh_1 = _valid_known_hosts("sftp.example.test")
    kh_2 = _valid_known_hosts("sftp.example.test")
    old_sftp = {
        "base_path": "/files",
        "domain": "https://files.example.test",
        "host": "sftp.example.test",
        "port": 22,
        "username": "u-old",
        "password": "p-old",
        "known_hosts": kh_1,
    }
    for change in (
        {"host": "evil.example.test"},
        {"port": 2222},
        {"username": "u-new"},
        {"knownHosts": kh_2},
    ):
        req = {
            "basePath": "/files",
            "domain": "https://files.example.test",
            "host": "sftp.example.test",
            "port": 22,
            "username": "u-old",
            "knownHosts": kh_1,
            **change,
        }
        with pytest.raises(RequestValidationError):
            FileConfigServiceImpl._config(FileStorageEnum.SFTP.code, req, old_sftp)


def test_storage_location_changed_rejects_corrupt_or_missing_required_config_fields():
    """旧配置为空或缺失位置必有字段时直接报配置损坏，不用空字典或 None 伪装。"""
    with pytest.raises(ConfigurationException):
        FileConfigServiceImpl._storage_location_changed(
            FileStorageEnum.LOCAL.code,
            None,
            {"base_path": "/tmp/a", "domain": "https://files.example.test"},
        )
    with pytest.raises(ConfigurationException):
        FileConfigServiceImpl._storage_location_changed(
            FileStorageEnum.LOCAL.code,
            {"domain": "https://files.example.test"},
            {"base_path": "/tmp/a", "domain": "https://files.example.test"},
        )


# ---------------------------------------------------------------------------
# 6. 已有公开引用时禁止直接换域
# ---------------------------------------------------------------------------


async def test_update_config_rejects_domain_change_when_public_files_exist(monkeypatch, tmp_path):
    """存在公开登记文件时禁止直接换域；仅有私有文件或未改域时允许更新。"""
    allowed_root = tmp_path / "allowed"
    local_dir = allowed_root / "pub"
    local_dir.mkdir(parents=True)
    existing = FileConfigDO(
        id=15,
        name="local-pub",
        storage=FileStorageEnum.LOCAL.code,
        config={"base_path": str(local_dir), "domain": "https://old.example.test"},
    )

    # 有公开文件 -> 直接换域被拒
    service_pub = _make_config_service(
        monkeypatch,
        allowed_root=allowed_root,
        existing_configs=[existing],
        file_count=1,
        public_count=1,
    )
    with pytest.raises(ServiceException) as caught:
        await FileConfigServiceImpl.update_file_config.__wrapped__(
            service_pub,
            FileConfigSaveReqVO(
                id="15",
                name="local-pub",
                storage=FileStorageEnum.LOCAL.code,
                config={"basePath": str(local_dir), "domain": "https://new.example.test"},
            ),
        )
    assert caught.value.error_code is ErrorCodeConstants.FILE_CONFIG_HAS_FILE
    service_pub.mapper.update_by_id.assert_not_awaited()

    # 同域名改名称 -> 允许
    await FileConfigServiceImpl.update_file_config.__wrapped__(
        service_pub,
        FileConfigSaveReqVO(
            id="15",
            name="local-pub-renamed",
            storage=FileStorageEnum.LOCAL.code,
            config={"basePath": str(local_dir), "domain": "https://old.example.test"},
        ),
    )
    service_pub.mapper.update_by_id.assert_awaited_once()

    # 仅有私有文件（public_count == 0）-> 换域允许
    service_priv = _make_config_service(
        monkeypatch,
        allowed_root=allowed_root,
        existing_configs=[existing],
        file_count=2,
        public_count=0,
    )
    await FileConfigServiceImpl.update_file_config.__wrapped__(
        service_priv,
        FileConfigSaveReqVO(
            id="15",
            name="local-priv",
            storage=FileStorageEnum.LOCAL.code,
            config={"basePath": str(local_dir), "domain": "https://new.example.test"},
        ),
    )
    service_priv.mapper.update_by_id.assert_awaited_once()


# ---------------------------------------------------------------------------
# 7. 快速失败兜底项验证（区域显式校验、孤立签名类移除、分页与列表协议、SFTP 初始化与异常边界）
# ---------------------------------------------------------------------------


@pytest.mark.parametrize(
    "endpoint",
    [
        "s3.us-east-1.amazonaws.com",
        "oss-cn-hangzhou.aliyuncs.com",
        "cos.ap-shanghai.myqcloud.com",
        "tos-s3-cn-beijing.volces.com",
        "http://minio.internal:9000",
    ],
)
def test_s3_config_and_helpers_require_explicit_region(endpoint):
    """各 S3 提供方配置入口和 Helper 均要求显式 region，拒绝猜测默认区域。"""
    with pytest.raises(ValidationError, match="region"):
        S3FileClientConfig(
            endpoint=endpoint,
            bucket="demo-bucket",
            access_key="ak",
            access_secret="sk",
        )

    fake_cfg = SimpleNamespace(
        endpoint=endpoint,
        bucket="demo-bucket",
        access_key="ak",
        access_secret="sk",
        region=None,
        domain=None,
        enable_path_style_access=False,
    )
    for helper_call in (
        lambda: AliyunOssHelper.create_client(fake_cfg),
        lambda: TencentCosHelper.build_domain(fake_cfg),
        lambda: TencentCosHelper.create_client(fake_cfg),
        lambda: VolcanoTosHelper.create_client(fake_cfg),
        lambda: StandardS3Helper.create_client(fake_cfg),
    ):
        with pytest.raises(ValueError, match="region"):
            helper_call()


def test_orphan_cos_auth_url_generator_module_is_removed():
    """无生产消费者的自制 COS 签名模块已移除。"""
    assert (
        importlib.util.find_spec(
            "module_infra.framework.file.core.client.s3.myqcloud.cos_auth_url_generator"
        )
        is None
    )


async def test_s3_list_objects_rejects_truncated_response_without_next_token():
    """对象存储截断响应缺少续页标识时报错，末页允许缺少续页标识。"""
    s3_client = S3FileClient(
        7,
        S3FileClientConfig(
            endpoint="https://s3.us-east-1.amazonaws.com",
            bucket="demo",
            access_key="ak",
            access_secret="sk",
            region="us-east-1",
        ),
    )
    s3_client.sync_client = SimpleNamespace(
        list_objects_v2=lambda **kwargs: {"Contents": [], "IsTruncated": True}
    )
    with pytest.raises(ValueError, match="续页标识"):
        await s3_client.list_objects()

    s3_client.sync_client = SimpleNamespace(
        list_objects_v2=lambda **kwargs: {"Contents": [], "IsTruncated": False}
    )
    last_page = await s3_client.list_objects()
    assert last_page["isTruncated"] is False and last_page["nextMarker"] == ""


async def test_file_service_list_objects_rejects_missing_protocol_keys():
    """存储适配器缺少任一必有清单键时报协议错误，不伪造空目录或末页。"""
    base_payload = {"files": [], "directories": [], "isTruncated": False, "nextMarker": ""}
    for missing_key in ("files", "directories", "isTruncated", "nextMarker"):
        broken = {k: v for k, v in base_payload.items() if k != missing_key}
        service = FileServiceImpl()

        @asynccontextmanager
        async def _lease_broken(_config_id: int, payload=broken):
            yield SimpleNamespace(list_objects=AsyncMock(return_value=payload))

        service.file_config_service = SimpleNamespace(lease_file_client=_lease_broken)
        service.file_mapper = SimpleNamespace(
            select_by_config_and_prefix=AsyncMock(return_value=[])
        )
        with pytest.raises(ValueError, match="文件清单协议错误"):
            await service.list_objects(7, "", "/")


async def test_sftp_client_requires_init_and_known_hosts_only_converts_parse_errors(monkeypatch):
    """未初始化 SFTP 客户端直接报错；known_hosts 解析仅转换格式异常，不吞内部异常。"""
    cfg = SftpFileClientConfig(
        base_path="/files",
        domain="https://files.example.test",
        host="sftp.example.test",
        port=22,
        username="u",
        password="p",
        known_hosts=_valid_known_hosts("sftp.example.test"),
    )
    uninit_client = SftpFileClient(7, cfg)
    with pytest.raises(RuntimeError, match="未初始化"):
        await uninit_client.list_objects()

    def boom(_raw):
        raise RuntimeError("unexpected crypto backend failure")

    monkeypatch.setattr(asyncssh, "import_known_hosts", boom)
    with pytest.raises(RuntimeError, match="unexpected crypto backend failure"):
        SftpFileClientConfig.parse_known_hosts("anything")


async def test_s3_multipart_conditional_copy_uses_if_none_match_and_aborts_on_conflict():
    """超过单次阈值的大对象 S3 条件复制走分片 CopySourceIfMatch + CompleteMultipartUpload(IfNoneMatch='*')，失败必终止分片。"""
    s3_client = S3FileClient(
        7,
        S3FileClientConfig(
            endpoint="https://s3.us-east-1.amazonaws.com",
            bucket="demo",
            access_key="ak",
            access_secret="sk",
            region="us-east-1",
        ),
    )
    large_size = S3FileClient._MULTIPART_COPY_PART_SIZE + 1024
    calls: list[tuple[str, dict]] = []

    class _MultipartFakeBoto:
        def __init__(self, complete_error: Exception | None = None):
            self.complete_error = complete_error

        def head_object(self, **kwargs):
            calls.append(("head_object", kwargs))
            if kwargs["Key"] == "dst.bin":
                raise ClientError(
                    {"Error": {"Code": "404"}, "ResponseMetadata": {"HTTPStatusCode": 404}},
                    "HeadObject",
                )
            return {
                "ContentLength": large_size,
                "VersionId": "source-version",
                "ETag": '"src-etag-1"',
                "ContentType": "application/octet-stream",
            }

        def create_multipart_upload(self, **kwargs):
            calls.append(("create_multipart_upload", kwargs))
            return {"UploadId": "upload-123"}

        def upload_part_copy(self, **kwargs):
            calls.append(("upload_part_copy", kwargs))
            return {"CopyPartResult": {"ETag": f'"part-{kwargs["PartNumber"]}"'}}

        def complete_multipart_upload(self, **kwargs):
            calls.append(("complete_multipart_upload", kwargs))
            if self.complete_error is not None:
                raise self.complete_error
            return {"ETag": '"final-etag"', "VersionId": "target-version"}

        def abort_multipart_upload(self, **kwargs):
            calls.append(("abort_multipart_upload", kwargs))

    # 1) 成功路径
    s3_client.sync_client = _MultipartFakeBoto()
    await s3_client.copy_if_absent("src.bin", "dst.bin")
    upload_parts = [payload for name, payload in calls if name == "upload_part_copy"]
    assert len(upload_parts) == 2
    assert all(p["CopySource"]["VersionId"] == "source-version" for p in upload_parts)
    assert all(p["CopySourceIfMatch"] == '"src-etag-1"' for p in upload_parts)
    complete_call = next(payload for name, payload in calls if name == "complete_multipart_upload")
    assert complete_call["IfNoneMatch"] == "*"
    assert not any(name == "abort_multipart_upload" for name, _ in calls)

    # 2) CompleteMultipartUpload 返回 412 -> 映射 FileExistsError 并终止分片
    calls.clear()
    s3_client.sync_client = _MultipartFakeBoto(
        complete_error=ClientError(
            {"Error": {"Code": "PreconditionFailed"}, "ResponseMetadata": {"HTTPStatusCode": 412}},
            "CompleteMultipartUpload",
        )
    )
    with pytest.raises(FileExistsError):
        await s3_client.copy_if_absent("src.bin", "dst.bin")
    assert any(
        name == "abort_multipart_upload" and payload["UploadId"] == "upload-123"
        for name, payload in calls
    )

    # 3) 服务端不支持 IfNoneMatch (501) -> 映射 NotImplementedError 并终止分片
    calls.clear()
    s3_client.sync_client = _MultipartFakeBoto(
        complete_error=ClientError(
            {"Error": {"Code": "NotImplemented"}, "ResponseMetadata": {"HTTPStatusCode": 501}},
            "CompleteMultipartUpload",
        )
    )
    with pytest.raises(NotImplementedError):
        await s3_client.copy_if_absent("src.bin", "dst.bin")
    assert any(name == "abort_multipart_upload" for name, _ in calls)


async def test_db_file_client_exact_matching_under_case_insensitive_collation():
    """DBFileClient 在大小写不敏感且忽略尾空格的数据库上按精确键读写、列举、删除与改名。"""
    engine = _create_nocase_sqlite_engine()
    try:
        with Session(engine) as sync_session:
            now = _utc_now()

            class _SessionProxy:
                async def execute(self, stmt, params=None):
                    return sync_session.execute(stmt, params)

                async def flush(self):
                    sync_session.flush()

            @asynccontextmanager
            async def _scope(*, for_write: bool = False):
                yield _SessionProxy()

            async def _insert(row: FileContentDO):
                row.create_time = now
                row.update_time = now
                row.deleted = False
                sync_session.add(row)
                sync_session.flush()
                return row

            async def _read_primary(stmt):
                return sync_session.execute(stmt.where(FileContentDO.deleted.is_(False)))

            content_mapper = FileContentMapper()
            content_mapper._get_session_scope = _scope
            content_mapper.insert = _insert
            content_mapper.read_from_primary = _read_primary
            content_mapper.read = _read_primary

            client = DBFileClient(
                1,
                DBFileClientConfig(domain="https://files.example.test"),
                content_mapper,
            )
            await client.init()
            _, cleanup = await client.upload("probe.txt", b"PROBE", "text/plain")
            await cleanup()
            with pytest.raises(FileNotFoundError):
                await client.get_content("probe.txt")
            _, rollback = await client.upload("Docs/a.txt", b"UPPER_CONTENT", "text/plain")
            await client.upload("docs/a.txt", b"LOWER_CONTENT", "text/plain")
            sync_session.commit()

            assert await client.get_content("Docs/a.txt") == b"UPPER_CONTENT"
            assert await client.get_content("docs/a.txt") == b"LOWER_CONTENT"
            with pytest.raises(FileNotFoundError):
                await client.get_content("DOCS/A.TXT")
            with pytest.raises(FileNotFoundError):
                await client.get_content("docs/a.txt ")

            listed_upper = await client.list_objects(prefix="Docs/", delimiter="/")
            assert [f["key"] for f in listed_upper["files"]] == ["Docs/a.txt"]

            await client.rename("Docs/a.txt", "Docs/b.txt")
            sync_session.commit()
            await client.upload("Docs/a.txt", b"REPLACEMENT", "text/plain")
            with pytest.raises(FileExistsError):
                await rollback()
            assert await client.get_content("Docs/a.txt") == b"REPLACEMENT"
            assert await client.get_content("Docs/b.txt") == b"UPPER_CONTENT"
            assert await client.get_content("docs/a.txt") == b"LOWER_CONTENT"

            await client.delete("Docs/b.txt")
            sync_session.commit()
            assert await client.get_content("docs/a.txt") == b"LOWER_CONTENT"
            with pytest.raises(FileNotFoundError):
                await client.get_content("Docs/b.txt")
    finally:
        engine.dispose()


async def test_local_and_sftp_copy_if_absent_are_exclusive_for_files_and_dirs(tmp_path):
    """本地与 SFTP 的 copy_if_absent 独占创建目标文件与目录，目标已存在时报 FileExistsError 且不覆盖。"""
    base_dir = tmp_path / "local"
    base_dir.mkdir()
    local = LocalFileClient(
        7, LocalFileClientConfig(base_path=str(base_dir), domain="https://files.example.test")
    )
    await local.init()
    await local.upload("src.txt", b"SRC", "text/plain")
    await local.upload("existing.txt", b"KEEP", "text/plain")
    (base_dir / "dir_src").mkdir()
    (base_dir / "dir_exist").mkdir()

    await local.copy_if_absent("src.txt", "fresh.txt")
    assert await local.get_content("fresh.txt") == b"SRC"
    with pytest.raises(FileExistsError):
        await local.copy_if_absent("src.txt", "existing.txt")
    assert await local.get_content("existing.txt") == b"KEEP"

    await local.copy_if_absent("dir_src/", "dir_fresh/")
    assert (base_dir / "dir_fresh").is_dir()
    with pytest.raises(FileExistsError):
        await local.copy_if_absent("dir_src/", "dir_exist/")

    # SFTP 独占复制（目录与文件）
    sftp_cfg = SftpFileClientConfig(
        base_path="/files",
        domain="https://files.example.test",
        host="sftp.example.test",
        port=22,
        username="u",
        password="p",
        known_hosts=_valid_known_hosts("sftp.example.test"),
    )
    sftp_client = SftpFileClient(8, sftp_cfg)
    await sftp_client.init()

    store_files: dict[str, bytes] = {"/files/src.txt": b"SFTP_SRC", "/files/exist.txt": b"KEEP"}
    store_dirs: set[str] = {"/files", "/files/dir_src", "/files/dir_exist"}

    class _FakeSftpHandle:
        def __init__(self, path: str, mode: str):
            self.path = path
            self.mode = mode
            self.buf = bytearray()
            self.offset = 0

        async def __aenter__(self):
            return self

        async def __aexit__(self, *args):
            if "x" in self.mode:
                if self.path == "/files/replaced.txt":
                    store_files[self.path] = b"replacement"
                    raise OSError("close failed")
                store_files[self.path] = bytes(self.buf)

        async def read(self, size: int = -1):
            data = store_files[self.path]
            if self.offset >= len(data):
                return b""
            if size < 0:
                chunk = data[self.offset :]
            else:
                chunk = data[self.offset : self.offset + size]
            self.offset += len(chunk)
            return chunk

        async def write(self, data: bytes):
            self.buf.extend(data)

    class _FakeSftp:
        async def makedirs(self, path: str, exist_ok: bool = False):
            store_dirs.add(path)

        async def mkdir(self, path: str):
            if path in store_dirs:
                raise asyncssh.SFTPFileAlreadyExists("exists")
            store_dirs.add(path)

        async def stat(self, path: str):
            if path in store_dirs:
                return SimpleNamespace(permissions=stat.S_IFDIR | 0o755)
            if path in store_files:
                return SimpleNamespace(permissions=stat.S_IFREG | 0o644)
            raise asyncssh.SFTPNoSuchFile("missing")

        def open(self, path: str, mode: str):
            if mode == "rb":
                if path not in store_files:
                    raise asyncssh.SFTPNoSuchFile("missing")
                return _FakeSftpHandle(path, mode)
            if mode == "xb":
                if path in store_files:
                    raise asyncssh.SFTPFileAlreadyExists("exists")
                return _FakeSftpHandle(path, mode)
            raise AssertionError(f"unexpected mode: {mode}")

        async def remove(self, path: str):
            store_files.pop(path, None)

    @asynccontextmanager
    async def _fake_open():
        yield _FakeSftp()

    sftp_client._client = _fake_open  # type: ignore[method-assign]
    with pytest.raises(FileExistsError):
        await sftp_client.upload("exist.txt", b"REPLACE")
    assert store_files["/files/exist.txt"] == b"KEEP"
    await sftp_client.copy_if_absent("src.txt", "fresh.txt")
    assert store_files["/files/fresh.txt"] == b"SFTP_SRC"
    with pytest.raises(OSError, match="close failed"):
        await sftp_client.copy_if_absent("src.txt", "replaced.txt")
    assert store_files["/files/replaced.txt"] == b"replacement"
    with pytest.raises(FileExistsError):
        await sftp_client.copy_if_absent("src.txt", "exist.txt")
    assert store_files["/files/exist.txt"] == b"KEEP"
    await sftp_client.copy_if_absent("dir_src/", "dir_fresh/")
    assert "/files/dir_fresh" in store_dirs
    with pytest.raises(FileExistsError):
        await sftp_client.copy_if_absent("dir_src/", "dir_exist/")


def _service_with_storage(storage, insert):
    @asynccontextmanager
    async def transaction():
        yield SimpleNamespace()

    @asynccontextmanager
    async def lease(_config_id):
        yield storage, SimpleNamespace(id=7, status=1)

    service = FileServiceImpl()
    service.database = SimpleNamespace(transaction=transaction, in_transaction=lambda: False)
    service.file_config_service = SimpleNamespace(
        lease_file_client_with_snapshot=lease,
        verify_upload_config_locked=AsyncMock(),
    )
    service.file_mapper = SimpleNamespace(insert=AsyncMock(side_effect=insert))
    return service


def _rename_service(client, on_exit, key="a.txt"):
    @asynccontextmanager
    async def lease(config_id):
        yield client

    @asynccontextmanager
    async def transaction():
        lock = SimpleNamespace(scalar_one_or_none=lambda: 7)
        yield SimpleNamespace(execute=AsyncMock(return_value=lock))
        on_exit()

    row = FileDO(
        id=1,
        config_id=7,
        storage_path=key,
        name="a.txt",
        visibility=FileVisibilityEnum.PRIVATE.code,
    )
    service = FileServiceImpl()
    service.file_config_service = SimpleNamespace(lease_file_client=lease)
    service.database = SimpleNamespace(transaction=transaction, in_transaction=lambda: False)
    service.file_mapper = SimpleNamespace(
        select_by_storage_path=AsyncMock(side_effect=lambda _, path: row if key == path else None),
        select_by_config_and_prefix=AsyncMock(
            side_effect=lambda _, prefix: [row] if key.startswith(prefix) else []
        ),
        update_by_id=AsyncMock(),
    )
    return service


@pytest.fixture
def file_transaction():
    registry = Mock()
    registry.settings.after_commit_result_limit = 3
    entry = registry.acquire.return_value
    entry.source.name = entry.source.role = "primary"
    entry.engine.dialect.name = "sqlite"
    entry.statement_timeout_seconds = entry.cleanup_timeout_seconds = 2
    context = Mock()
    context.current.return_value = None
    database = TransactionManager(registry, context, Mock())
    session = SimpleNamespace(
        begin=AsyncMock(),
        execute=AsyncMock(return_value=SimpleNamespace(scalar_one_or_none=lambda: 7)),
        flush=AsyncMock(),
        commit=AsyncMock(),
        rollback=AsyncMock(),
        close=AsyncMock(),
        sync_session=SimpleNamespace(boundary=nullcontext),
        _timed_out=False,
    )
    database._session = Mock(return_value=session)
    return database, session


@pytest.mark.parametrize("entrypoint", ["full", "business", "avatar", "api", "local"])
@pytest.mark.parametrize("outer", ["commit", "rollback"])
async def test_external_upload_rejects_outer_transaction_before_writing(
    file_transaction, entrypoint, outer, tmp_path
):
    database, session = file_transaction
    backend = _VersionedS3()
    png = b"\x89PNG\r\n\x1a\n" + b"\x00" * 16

    async def insert(row):
        row.id = 11
        return row

    if entrypoint == "local":
        storage = LocalFileClient(
            7, LocalFileClientConfig(base_path=str(tmp_path), domain="https://files.example.test")
        )
        await storage.init()
    else:
        storage = _memory_s3(backend)

    service = _service_with_storage(storage, insert)
    service.database = database
    rejected = None
    expected = (
        pytest.raises(RuntimeError, match="caller rollback")
        if outer == "rollback"
        else nullcontext()
    )
    async with asyncio.timeout(5):
        with expected:
            async with database.transaction():
                assert database.in_transaction()
                try:
                    if entrypoint in ("full", "local"):
                        await service.create_file_full(
                            b"new", FileVisibilityEnum.PUBLIC, name="new.txt", path="new.txt"
                        )
                    elif entrypoint == "business":
                        await service.create_business_file(
                            b"new", "new.txt", FileUploadUsageEnum.FORM_FILE
                        )
                    elif entrypoint == "avatar":
                        await service.create_app_avatar_file(png, "avatar.png")
                    else:
                        api = FileApiImpl()
                        api.file_service = service
                        await api.upload_file(b"new", FileVisibilityEnum.PRIVATE, name="new.txt")
                except ServiceException as error:
                    rejected = error.error_code
                session.commit.assert_not_awaited()
                session.rollback.assert_not_awaited()
                if outer == "rollback":
                    raise RuntimeError("caller rollback")

    assert session.commit.await_count == int(outer == "commit")
    assert session.rollback.await_count == int(outer == "rollback")
    if entrypoint == "local":
        assert list(tmp_path.iterdir()) == []
    else:
        assert backend.put_calls == backend.removed == []
        assert not backend.objects
    service.file_mapper.insert.assert_not_awaited()
    assert rejected is GlobalErrorCodeConstants.CONFLICT
    service.file_config_service.verify_upload_config_locked.assert_not_awaited()


@pytest.mark.parametrize("outcome", ["commit", "caller_rollback", "insert_fail"])
async def test_db_upload_shares_the_callers_transaction(file_transaction, outcome):
    database, session = file_transaction
    insert_failure = RuntimeError("db insert failed")

    async def insert_content(row):
        assert database.current().session is session
        row.id = 11
        return row

    async def insert_meta(row):
        assert database.current().session is session
        if outcome == "insert_fail":
            raise insert_failure
        row.id = 11
        return row

    content_mapper = SimpleNamespace(
        insert=AsyncMock(side_effect=insert_content), soft_delete_by_condition=AsyncMock()
    )
    client = DBFileClient(
        7, DBFileClientConfig(domain="https://files.example.test"), content_mapper
    )
    service = _service_with_storage(client, insert_meta)
    service.database = database
    expected = (
        pytest.raises(RuntimeError, match="caller rollback")
        if outcome == "caller_rollback"
        else pytest.raises(RuntimeError, match="db insert failed")
        if outcome == "insert_fail"
        else nullcontext()
    )
    async with asyncio.timeout(5):
        with expected:
            async with database.transaction():
                file_id, _, config_id, path = await service.create_file_full(
                    b"new", FileVisibilityEnum.PRIVATE, name="new.txt", path="new.txt"
                )
                assert (file_id, config_id, path) == (11, 7, "new.txt")
                session.commit.assert_not_awaited()
                session.rollback.assert_not_awaited()
                if outcome == "caller_rollback":
                    raise RuntimeError("caller rollback")

    session.begin.assert_awaited_once()
    assert session.commit.await_count == int(outcome == "commit")
    assert session.rollback.await_count == int(outcome != "commit")
    service.file_config_service.verify_upload_config_locked.assert_awaited_once()
    content_mapper.insert.assert_awaited_once()
    service.file_mapper.insert.assert_awaited_once()
    assert content_mapper.insert.await_args.args[0].path == "new.txt"
    assert service.file_mapper.insert.await_args.args[0].storage_path == "new.txt"
    content_mapper.soft_delete_by_condition.assert_not_awaited()


@pytest.mark.parametrize("outcome", ["commit", "insert_fail", "commit_unknown"])
async def test_standalone_business_upload_registers_or_undoes_its_version(
    file_transaction, outcome, monkeypatch
):
    log = Mock()
    monkeypatch.setattr("module_infra.service.file.file_service_impl.logger", log)
    database, session = file_transaction
    backend = _VersionedS3()
    failure = RuntimeError("registration failed")
    if outcome == "commit_unknown":
        session.commit.side_effect = TimeoutError("commit timeout")

    async def insert(row):
        assert database.in_transaction()
        assert backend.objects[row.storage_path][0] == b"new"
        if outcome == "insert_fail":
            raise failure
        row.id = 11
        return row

    service = _service_with_storage(_memory_s3(backend), insert)
    service.database = database
    async with asyncio.timeout(5):
        if outcome == "insert_fail":
            with pytest.raises(RuntimeError) as caught:
                await service.create_business_file(b"new", "new.txt", FileUploadUsageEnum.FORM_FILE)
            assert caught.value is failure
        elif outcome == "commit_unknown":
            with pytest.raises(DatabaseException) as caught:
                await service.create_business_file(b"new", "new.txt", FileUploadUsageEnum.FORM_FILE)
            assert caught.value.outcome is TransactionOutcome.UNKNOWN
        else:
            url = await service.create_business_file(
                b"new", "new.txt", FileUploadUsageEnum.FORM_FILE
            )

    service.file_config_service.verify_upload_config_locked.assert_awaited_once()
    service.file_mapper.insert.assert_awaited_once()
    path = service.file_mapper.insert.await_args.args[0].storage_path
    assert path.startswith("usage/form-file/")
    assert [call["Key"] for call in backend.put_calls] == [path]
    if outcome == "insert_fail":
        session.rollback.assert_awaited_once()
        assert backend.removed == [(path, "1")]
        assert not backend.objects
        log.warning.assert_not_called()
    elif outcome == "commit_unknown":
        session.commit.assert_awaited_once()
        assert backend.removed == []
        assert backend.objects[path][0] == b"new"
        log.warning.assert_called_once()
        assert "transaction_uncertain" in str(log.warning.call_args)
        assert path not in str(log.warning.call_args)
    else:
        session.commit.assert_awaited_once()
        assert url == f"/admin-api/infra/file/private/7/{path}"
        assert backend.removed == []
        assert backend.objects[path][0] == b"new"
        log.warning.assert_not_called()


@pytest.mark.parametrize("outer", [None, "commit", "rollback"])
async def test_rename_needs_its_own_transaction_and_retires_only_after_commit(
    file_transaction, outer
):
    database, session = file_transaction
    backend = _VersionedS3()
    backend.seed("a.txt", b"source")
    service = _rename_service(_memory_s3(backend), lambda: None)
    service.database = database
    lease = Mock(wraps=service.file_config_service.lease_file_client)
    service.file_config_service.lease_file_client = lease
    commits_at_delete = []
    delete = backend.delete_object

    def record_delete(**kwargs):
        commits_at_delete.append(session.commit.await_count)
        return delete(**kwargs)

    backend.delete_object = record_delete
    async with asyncio.timeout(5):
        if outer is None:
            await service.rename_object(7, "a.txt", "b.txt")
            service.file_mapper.update_by_id.assert_awaited_once()
            session.commit.assert_awaited_once()
            session.rollback.assert_not_awaited()
            assert commits_at_delete == [1]
            assert backend.removed == [("a.txt", "1")]
            assert backend.objects["b.txt"][0] == b"source"
            return

        expected = (
            pytest.raises(RuntimeError, match="outer rollback")
            if outer == "rollback"
            else nullcontext()
        )
        with expected:
            async with database.transaction():
                assert database.in_transaction()
                rejection = None
                try:
                    await service.rename_object(7, "a.txt", "b.txt")
                except ServiceException as error:
                    rejection = error.error_code
                session.commit.assert_not_awaited()
                if outer == "rollback":
                    raise RuntimeError("outer rollback")

    assert session.commit.await_count == int(outer == "commit")
    assert session.rollback.await_count == int(outer == "rollback")
    assert commits_at_delete == []
    assert backend.put_calls == backend.source_versions == []
    assert set(backend.objects) == {"a.txt"}
    assert backend.objects["a.txt"][0] == b"source"
    assert rejection is GlobalErrorCodeConstants.CONFLICT
    lease.assert_not_called()
    session.execute.assert_not_awaited()
    service.file_mapper.update_by_id.assert_not_awaited()


async def test_inner_commit_during_rename_update_does_not_authorize_source_retirement():
    backend = _VersionedS3()
    backend.seed("a.txt", b"source")
    service = _rename_service(_memory_s3(backend), lambda: None)
    failure = DatabaseException().set_outcome(TransactionOutcome.COMMITTED)
    service.file_mapper.update_by_id.side_effect = failure
    with pytest.raises(DatabaseException) as caught:
        await service.rename_object(7, "a.txt", "b.txt")
    assert caught.value is failure
    service.file_mapper.update_by_id.assert_awaited_once()
    assert backend.removed == []
    assert backend.objects["a.txt"][0] == backend.objects["b.txt"][0] == b"source"


def _upload_failing_on_transaction_exit(backend, failure):
    @asynccontextmanager
    async def transaction():
        yield
        raise failure

    service = _service_with_storage(_memory_s3(backend), None)
    service.database.transaction = transaction
    return service


@pytest.mark.parametrize("operation", ["upload", "rename"])
@pytest.mark.parametrize(
    "case",
    [
        "rollback_marked_committed",
        "commit_marked_uncommitted",
        "retryable_commit",
        "unknown_cause",
        "unknown_context",
        "unknown_in_cause_group",
        "conflicting_group",
        "unsettled_group_member",
        "wrapped_partial_group",
        "independent_timeout",
    ],
)
async def test_registration_conflicting_or_incomplete_evidence_keeps_every_version(
    operation, case, monkeypatch
):
    log = Mock()
    monkeypatch.setattr("module_infra.service.file.file_service_impl.logger", log)
    rollback = DatabaseException(DatabaseErrorCodes.DEADLOCK).set_outcome(
        TransactionOutcome.ROLLED_BACK
    )
    committed = DatabaseException().set_outcome(TransactionOutcome.COMMITTED)
    unknown = DatabaseException().set_outcome(TransactionOutcome.UNKNOWN)
    failure = rollback
    if case == "rollback_marked_committed":
        rollback.committed = True
    elif case == "commit_marked_uncommitted":
        committed.committed = False
        failure = committed
    elif case == "retryable_commit":
        committed.retryable = True
        failure = committed
    elif case == "unknown_cause":
        rollback.__cause__ = unknown
    elif case == "unknown_context":
        rollback.__context__ = unknown
    elif case == "unknown_in_cause_group":
        rollback.__cause__ = ExceptionGroup("inner", [unknown])
    elif case == "conflicting_group":
        failure = ExceptionGroup("different outcomes", [rollback, committed])
    elif case == "unsettled_group_member":
        failure = ExceptionGroup("partial evidence", [rollback, RuntimeError("unsettled")])
    elif case == "wrapped_partial_group":
        failure = RuntimeError("transaction exit")
        failure.__cause__ = ExceptionGroup(
            "partial evidence", [rollback, RuntimeError("unsettled")]
        )
    elif case == "independent_timeout":
        rollback.__cause__ = ExceptionGroup("other operation", [TimeoutError()])

    def fail():
        raise failure

    backend = _VersionedS3()
    if operation == "rename":
        backend.seed("a.txt", b"source")
        service = _rename_service(_memory_s3(backend), fail)
        with pytest.raises(type(failure)) as caught:
            await service.rename_object(7, "a.txt", "b.txt")
        service.file_mapper.update_by_id.assert_awaited_once()
        assert backend.objects["a.txt"][0] == b"source"
    else:
        service = _upload_failing_on_transaction_exit(backend, failure)
        with pytest.raises(type(failure)) as caught:
            await service.create_file_full(
                b"source", FileVisibilityEnum.PRIVATE, name="b.txt", path="b.txt"
            )
        service.file_mapper.insert.assert_awaited_once()
    assert caught.value is failure
    assert [call["Key"] for call in backend.put_calls] == ["b.txt"]
    assert backend.removed == []
    assert backend.objects["b.txt"][0] == b"source"
    log.warning.assert_called_once()
    assert "transaction_uncertain" in str(log.warning.call_args)
    assert "b.txt" not in str(log.warning.call_args)


@pytest.mark.parametrize(
    "outcome",
    [
        None,
        TransactionOutcome.UNKNOWN,
        TransactionOutcome.NOT_EXECUTED,
        TransactionOutcome.ROLLED_BACK,
        TransactionOutcome.COMMITTED,
    ],
)
async def test_upload_after_insert_only_undoes_a_confirmed_uncommitted_version(outcome):
    backend = _VersionedS3()
    failure = DatabaseException(DatabaseErrorCodes.DEADLOCK)
    if outcome is not None:
        failure.set_outcome(outcome)
    service = _upload_failing_on_transaction_exit(backend, failure)
    with pytest.raises(DatabaseException) as caught:
        await service.create_file_full(
            b"source", FileVisibilityEnum.PRIVATE, name="b.txt", path="b.txt"
        )
    assert caught.value is failure
    service.file_mapper.insert.assert_awaited_once()
    assert [call["Key"] for call in backend.put_calls] == ["b.txt"]
    if outcome in (None, TransactionOutcome.UNKNOWN, TransactionOutcome.COMMITTED):
        assert backend.removed == []
        assert backend.objects["b.txt"][0] == b"source"
    else:
        assert backend.removed == [("b.txt", "1")]
        assert "b.txt" not in backend.objects


@pytest.mark.parametrize("kind", ["missing", "unknown", "wrapped", "group", "plain"])
async def test_rename_keeps_both_objects_when_commit_cannot_be_proven(kind, monkeypatch):
    log = Mock()
    monkeypatch.setattr("module_infra.service.file.file_service_impl.logger", log)
    backend = _VersionedS3()
    backend.seed("a.txt", b"source")
    cause = DatabaseException(DatabaseErrorCodes.STATEMENT_TIMEOUT)
    if kind != "missing":
        cause.set_outcome(TransactionOutcome.UNKNOWN)
    failure = cause
    if kind in {"wrapped", "group", "plain"}:
        failure = RuntimeError("transaction exit")
        if kind != "plain":
            failure.__cause__ = cause
        if kind == "group":
            failure = ExceptionGroup("transaction", [failure])

    def fail():
        raise failure

    service = _rename_service(_memory_s3(backend), fail)
    with pytest.raises(type(failure)) as caught:
        await service.rename_object(7, "a.txt", "b.txt")
    service.file_mapper.update_by_id.assert_awaited_once()
    assert caught.value is failure
    assert backend.removed == []
    assert backend.objects["a.txt"][0] == backend.objects["b.txt"][0] == b"source"
    log.warning.assert_called_once()
    record = log.warning.call_args
    assert "transaction_uncertain" in record.args[0]
    assert "a.txt" not in str(record) and "b.txt" not in str(record)


@pytest.mark.parametrize(
    "outcome",
    [TransactionOutcome.NOT_EXECUTED, TransactionOutcome.ROLLED_BACK, TransactionOutcome.COMMITTED],
)
async def test_rename_cleans_exact_copy_versions_and_preserves_transaction_error(outcome):
    backend = _VersionedS3()
    backend.seed("a.txt", b"source")
    failure = DatabaseException(DatabaseErrorCodes.DEADLOCK).set_outcome(outcome)

    def fail():
        raise failure

    with pytest.raises(DatabaseException) as caught:
        await _rename_service(_memory_s3(backend), fail).rename_object(7, "a.txt", "b.txt")
    assert caught.value is failure
    assert backend.removed == (
        [("a.txt", "1")] if outcome is TransactionOutcome.COMMITTED else [("b.txt", "2")]
    )
    assert backend.source_versions == ["1"]


@pytest.mark.parametrize(
    "replaced,rollback", [("a.txt", False), ("b.txt", False), ("b.txt", True), ("a.txt", True)]
)
async def test_rename_never_deletes_a_replacement_at_transaction_exit(replaced, rollback):
    backend = _VersionedS3()
    backend.seed("a.txt", b"source")
    failure = DatabaseException(DatabaseErrorCodes.DEADLOCK).set_outcome(
        TransactionOutcome.ROLLED_BACK
    )

    def replace():
        backend.seed(replaced, b"replacement")
        if rollback:
            raise failure

    with pytest.raises(DatabaseException if rollback else ServiceException) as caught:
        await _rename_service(_memory_s3(backend), replace).rename_object(7, "a.txt", "b.txt")
    if rollback:
        assert caught.value is failure
    else:
        assert caught.value.error_code is ErrorCodeConstants.FILE_RENAME_SOURCE_PENDING
    assert backend.objects[replaced][0] == b"replacement"
    assert backend.objects["b.txt" if replaced == "a.txt" else "a.txt"][0] == b"source"
    assert backend.removed == []


@pytest.mark.parametrize("destination", [False, True])
async def test_rename_refuses_missing_version_without_changing_registration(destination):
    backend = (
        _VersionedS3(return_target_version=False) if destination else _FakeCaseSensitiveS3Backend()
    )
    backend.seed("a.txt", b"source")
    service = _rename_service(_memory_s3(backend), lambda: None)
    with pytest.raises(ServiceException):
        await service.rename_object(7, "a.txt", "b.txt")
    assert backend.objects["a.txt"][0] == b"source"
    assert ("b.txt" in backend.objects) is destination
    assert backend.delete_calls == []
    service.file_mapper.update_by_id.assert_not_awaited()


@pytest.mark.parametrize("replacement", [False, True])
async def test_s3_direct_directory_copy_failure_rolls_back_only_unchanged_versions(replacement):
    backend = _VersionedS3()
    backend.seed("a/one", b"one")
    backend.seed("a/two", b"two")
    backend.get_paginator = Mock()
    backend.get_paginator.return_value.paginate.return_value = [
        backend.list_objects_v2(Bucket="files", Prefix="a/")
    ]
    failure = OSError("second copy failed")

    def fail_second(key):
        if key == "b/two":
            if replacement:
                backend.seed("b/one", b"replacement")
            raise failure

    backend.before_put_hook = fail_second
    with pytest.raises(OSError) as caught:
        await _memory_s3(backend).rename("a/", "b/")
    assert caught.value is failure
    assert backend.objects["a/one"][0] == b"one"
    assert backend.objects["a/two"][0] == b"two"
    if replacement:
        assert backend.objects["b/one"][0] == b"replacement"
        assert backend.removed == []
    else:
        assert "b/one" not in backend.objects
        assert backend.removed == [("b/one", "3")]


async def test_s3_copy_lost_response_keeps_both_keys_for_reconciliation(monkeypatch):
    backend = _VersionedS3()
    backend.seed("a.txt", b"source")
    put = backend.put_object
    log = Mock()
    monkeypatch.setattr("module_infra.framework.file.core.client.s3.s3_file_client.logger", log)

    def lose_response(**kwargs):
        put(**kwargs)
        raise TimeoutError("lost response")

    backend.put_object = lose_response
    service = _rename_service(_memory_s3(backend), lambda: None)
    with pytest.raises(TimeoutError, match="lost response"):
        await service.rename_object(7, "a.txt", "b.txt")
    assert set(backend.objects) == {"a.txt", "b.txt"}
    assert not backend.removed
    service.file_mapper.update_by_id.assert_not_awaited()
    log.warning.assert_called_once()
    assert "lost response" not in str(log.warning.call_args)


async def test_s3_direct_rename_retires_only_the_copied_version():
    backend = _VersionedS3()
    backend.seed("a.txt", b"source")
    await _memory_s3(backend).rename("a.txt", "b.txt")
    assert backend.removed == [("a.txt", "1")]
    assert backend.source_versions == ["1"]
    assert backend.objects["b.txt"][0] == b"source"


async def test_local_copy_cancelled_after_write_preserves_unregistered_target(
    tmp_path, monkeypatch
):
    client = LocalFileClient(
        7, LocalFileClientConfig(base_path=str(tmp_path), domain="https://files.example.test")
    )
    await client.init()
    await client.upload("a.txt", b"source")
    log = Mock()
    monkeypatch.setattr(
        "module_infra.framework.file.core.client.local.local_file_client.logger", log
    )
    loop = asyncio.get_running_loop()
    copy = client._copy_if_absent_sync

    def cancel_after_copy(*args):
        result = copy(*args)
        loop.call_soon_threadsafe(task.cancel)
        return result

    monkeypatch.setattr(client, "_copy_if_absent_sync", cancel_after_copy)
    service = _rename_service(client, lambda: None)
    async with asyncio.timeout(5):
        task = asyncio.create_task(service.rename_object(7, "a.txt", "b.txt"))
        with pytest.raises(asyncio.CancelledError):
            await task
    assert (tmp_path / "a.txt").read_bytes() == (tmp_path / "b.txt").read_bytes() == b"source"
    service.file_mapper.update_by_id.assert_not_awaited()
    log.warning.assert_called_once()


@pytest.mark.parametrize("directory", [False, True])
@pytest.mark.parametrize("rollback", [False, True])
async def test_local_rename_keeps_replaced_file_or_directory(tmp_path, directory, rollback):
    client = LocalFileClient(
        7, LocalFileClientConfig(base_path=str(tmp_path), domain="https://files.example.test")
    )
    await client.init()
    key = "a/a.txt" if directory else "a.txt"
    await client.upload(key, b"source")
    side = "b" if rollback else "a"
    if directory:
        (tmp_path / "a/empty").mkdir()
        replaced = tmp_path / side / "empty"
    else:
        replaced = tmp_path / f"{side}.txt"
    failure = DatabaseException(DatabaseErrorCodes.DEADLOCK).set_outcome(
        TransactionOutcome.ROLLED_BACK
    )

    def replace():
        replaced.rename(tmp_path / "original")
        if directory:
            replaced.mkdir()
        else:
            replaced.write_bytes(b"replacement")
        if rollback:
            raise failure

    service = _rename_service(client, replace, key)
    with pytest.raises(DatabaseException if rollback else ServiceException) as caught:
        await service.rename_object(7, "a/" if directory else key, "b" if directory else "b.txt")
    if rollback:
        assert caught.value is failure
    if directory:
        assert replaced.is_dir()
        untouched = "a" if rollback else "b"
        assert (tmp_path / untouched / "a.txt").read_bytes() == b"source"
    else:
        assert replaced.read_bytes() == b"replacement"


@pytest.mark.parametrize("rollback", [False, True])
async def test_rename_conditional_delete_failure_never_retries_by_key(rollback):
    backend = _VersionedS3()
    backend.seed("a.txt", b"source")
    backend.delete_object = Mock(
        side_effect=ClientError(
            {"Error": {"Code": "NotImplemented"}, "ResponseMetadata": {"HTTPStatusCode": 501}},
            "DeleteObject",
        )
    )
    failure = DatabaseException(DatabaseErrorCodes.DEADLOCK).set_outcome(
        TransactionOutcome.ROLLED_BACK
    )

    def finish():
        if rollback:
            raise failure

    with pytest.raises(DatabaseException if rollback else ServiceException) as caught:
        await _rename_service(_memory_s3(backend), finish).rename_object(7, "a.txt", "b.txt")
    if rollback:
        assert caught.value is failure
    backend.delete_object.assert_called_once_with(
        Bucket="files", Key="b.txt" if rollback else "a.txt", VersionId="2" if rollback else "1"
    )
    assert set(backend.objects) == {"a.txt", "b.txt"}


@pytest.mark.parametrize("marker", [False, True])
async def test_rename_s3_directory_retires_only_real_versions(marker):
    backend = _VersionedS3()
    backend.seed("a/a.txt", b"content")
    if marker:
        backend.seed("a/", b"")
    service = _rename_service(_memory_s3(backend), lambda: None, "a/a.txt")
    await service.rename_object(7, "a/", "b")
    assert backend.objects["b/a.txt"][0] == b"content"
    assert ("b/" in backend.objects) is marker
    assert backend.removed == ([("a/a.txt", "1"), ("a/", "2")] if marker else [("a/a.txt", "1")])


async def test_file_probe_mismatch_removes_only_its_uploaded_version():
    backend = _VersionedS3()
    client = _memory_s3(backend)
    read = client.get_content

    async def replace_then_read(path):
        backend.seed(path, b"replacement")
        return await read(path)

    client.get_content = replace_then_read
    config = SimpleNamespace(get_file_client=AsyncMock(return_value=client))
    with pytest.raises(ServiceException) as caught:
        await FileConfigServiceImpl.test_file_config(config, 7)
    assert caught.value.error_code is ErrorCodeConstants.FILE_CONFIG_TEST_FAILED
    path = backend.put_calls[0]["Key"]
    assert backend.objects[path][0] == b"replacement"
    assert backend.removed == [(path, "1")]


@pytest.mark.parametrize("client_type", [FtpFileClient, SftpFileClient])
async def test_no_probe_or_rename_writes_without_conditional_delete(client_type):
    client = client_type(7, SimpleNamespace())
    client.upload = AsyncMock()
    client.copy_if_absent = AsyncMock()
    client.delete = AsyncMock()
    config = SimpleNamespace(get_file_client=AsyncMock(return_value=client))
    with pytest.raises(ServiceException) as probe:
        await FileConfigServiceImpl.test_file_config(config, 7)
    assert probe.value.error_code is ErrorCodeConstants.FILE_CONFIG_TEST_FAILED
    with pytest.raises(ServiceException) as rename:
        await _rename_service(client, lambda: None).rename_object(7, "a.txt", "b.txt")
    assert rename.value.error_code is GlobalErrorCodeConstants.NOT_IMPLEMENTED
    client.upload.assert_not_awaited()
    client.copy_if_absent.assert_not_awaited()
    client.delete.assert_not_awaited()


def _memory_s3(backend):
    client = S3FileClient(7, SimpleNamespace(bucket="files"))
    client.domain = "https://files.example.test"
    client.sync_client = backend
    return client


@pytest.mark.parametrize("outcome", [TransactionOutcome.ROLLED_BACK, TransactionOutcome.UNKNOWN])
async def test_existing_object_survives_upload_and_registration_failure(outcome):
    backend = _FakeCaseSensitiveS3Backend()
    backend.seed("same.txt", b"earlier")
    original = backend.objects.copy()
    failure = DatabaseException(DatabaseErrorCodes.DEADLOCK).set_outcome(outcome)
    service = _service_with_storage(_memory_s3(backend), failure)

    with pytest.raises((ServiceException, DatabaseException)) as caught:
        await service.create_file_full(
            b"second", FileVisibilityEnum.PUBLIC, name="same.txt", path="same.txt"
        )
    assert backend.objects == original
    assert not backend.delete_calls
    assert caught.value.error_code is ErrorCodeConstants.FILE_PATH_EXISTS
    service.file_mapper.insert.assert_not_awaited()


async def test_s3_conditional_create_preserves_racing_writer():
    backend = _FakeCaseSensitiveS3Backend()
    backend.before_put_hook = lambda key: backend.seed(key, b"winner")
    with pytest.raises(FileExistsError):
        await _memory_s3(backend).upload("race.txt", b"loser", "text/plain")
    assert backend.put_calls[0]["IfNoneMatch"] == "*"
    assert backend.objects["race.txt"][0] == b"winner"
    assert not backend.delete_calls


async def test_local_exclusive_create_preserves_existing_file(tmp_path):
    client = LocalFileClient(7, SimpleNamespace(base_path=tmp_path, domain="https://files.test"))
    await client.init()
    target = tmp_path / "same.txt"
    target.write_bytes(b"original")
    with pytest.raises(FileExistsError):
        await client.upload("same.txt", b"new", "text/plain")
    assert target.read_bytes() == b"original"


async def test_rollback_keeps_local_replacement_with_identical_content(tmp_path):
    client = LocalFileClient(7, SimpleNamespace(base_path=tmp_path, domain="https://files.test"))
    await client.init()
    target = tmp_path / "new.txt"

    async def replace_before_rollback(row):
        other = tmp_path / "replacement.txt"
        other.write_bytes(target.read_bytes())
        other.replace(target)
        raise DatabaseException(DatabaseErrorCodes.DEADLOCK).set_outcome(
            TransactionOutcome.ROLLED_BACK
        )

    service = _service_with_storage(client, replace_before_rollback)
    with pytest.raises(DatabaseException):
        await service.create_file_full(
            b"same", FileVisibilityEnum.PRIVATE, name="new.txt", path="new.txt"
        )
    assert target.read_bytes() == b"same"


async def test_local_rollback_preserves_replacement_racing_with_removal(tmp_path, monkeypatch):
    client = LocalFileClient(7, SimpleNamespace(base_path=tmp_path, domain="https://files.test"))
    await client.init()
    target = tmp_path / "new.txt"
    incoming = tmp_path / "incoming.txt"
    incoming.write_bytes(b"winner")
    original_stat = Path.stat

    def race(path, **kwargs):
        info = original_stat(path, **kwargs)
        if path == target and incoming.exists():
            incoming.replace(target)
        return info

    async def fail_insert(row):
        monkeypatch.setattr(Path, "stat", race)
        raise RuntimeError("insert failed")

    service = _service_with_storage(client, fail_insert)
    with pytest.raises(RuntimeError, match="insert failed"):
        await service.create_file_full(
            b"loser", FileVisibilityEnum.PUBLIC, name="new.txt", path="new.txt"
        )
    assert target.read_bytes() == b"winner"
    assert list(tmp_path.iterdir()) == [target]


@pytest.mark.parametrize(
    "outcome", [None, TransactionOutcome.UNKNOWN, TransactionOutcome.COMMITTED]
)
async def test_missing_or_irreversible_database_outcome_keeps_created_version(outcome):
    backend = Mock()
    backend.put_object.return_value = {"VersionId": "first"}
    failure = DatabaseException(DatabaseErrorCodes.STATEMENT_TIMEOUT)
    if outcome is not None:
        failure.set_outcome(outcome)
    service = _service_with_storage(_memory_s3(backend), failure)
    with pytest.raises(DatabaseException) as caught:
        await service.create_file_full(
            b"new", FileVisibilityEnum.PRIVATE, name="new.txt", path="new.txt"
        )
    assert caught.value is failure
    backend.put_object.assert_called_once()
    service.file_mapper.insert.assert_awaited_once()
    backend.delete_object.assert_not_called()


async def test_s3_rollback_targets_only_created_version():
    backend = Mock()
    backend.put_object.side_effect = [{"VersionId": "first"}, {"VersionId": "second"}]

    async def replace_and_fail(row):
        backend.put_object(Bucket="files", Key=row.storage_path, Body=b"replacement")
        raise DatabaseException(DatabaseErrorCodes.DEADLOCK).set_outcome(
            TransactionOutcome.ROLLED_BACK
        )

    service = _service_with_storage(_memory_s3(backend), replace_and_fail)
    with pytest.raises(DatabaseException):
        await service.create_file_full(
            b"first", FileVisibilityEnum.PUBLIC, name="new.txt", path="new.txt"
        )
    backend.delete_object.assert_called_once_with(Bucket="files", Key="new.txt", VersionId="first")


@pytest.mark.parametrize("storage", ["ftp", "s3"])
async def test_unsupported_exclusive_creation_never_falls_back_to_overwriting(storage):
    if storage == "ftp":
        client = FtpFileClient(7, SimpleNamespace())
        client.upload = AsyncMock()
    else:
        client = _memory_s3(_FakeCaseSensitiveS3Backend(support_if_none_match=False))
    service = _service_with_storage(client, None)
    with pytest.raises(ServiceException) as caught:
        await service.create_file_full(
            b"upload", FileVisibilityEnum.PUBLIC, name="new.txt", path="new.txt"
        )
    assert caught.value.error_code is GlobalErrorCodeConstants.NOT_IMPLEMENTED
    service.file_mapper.insert.assert_not_awaited()
    if storage == "ftp":
        client.upload.assert_not_awaited()
    else:
        assert len(client.sync_client.put_calls) == 1
        assert not client.sync_client.objects


async def test_sftp_write_failure_after_exclusive_open_is_not_a_conflict():
    client = SftpFileClient(7, SimpleNamespace(domain="https://files.test"))
    client._path = Mock(return_value="/files/file.txt")
    stream = AsyncMock()
    stream.write.side_effect = asyncssh.SFTPFailure("write failed")
    remote = Mock(makedirs=AsyncMock(), exists=AsyncMock(return_value=True))
    remote.open.return_value = AsyncMock()
    remote.open.return_value.__aenter__.return_value = stream

    @asynccontextmanager
    async def connect():
        yield remote

    client._client = connect
    with pytest.raises(asyncssh.SFTPFailure, match="write failed"):
        await client.upload("file.txt", b"new")
    remote.exists.assert_not_awaited()


async def test_unversioned_object_is_retained_when_rollback_cannot_identify_the_write():
    backend = _FakeCaseSensitiveS3Backend()
    failure = DatabaseException(DatabaseErrorCodes.DEADLOCK).set_outcome(
        TransactionOutcome.ROLLED_BACK
    )
    service = _service_with_storage(_memory_s3(backend), failure)
    with pytest.raises(DatabaseException):
        await service.create_file_full(
            b"new", FileVisibilityEnum.PUBLIC, name="new.txt", path="new.txt"
        )
    assert not backend.delete_calls
    assert backend.objects["new.txt"][0] == b"new"


async def test_save_file_preserves_uploaded_object_on_unknown_commit_and_cleans_on_rollback(
    tmp_path,
):
    """外部上传登记确定回滚时清理已上传对象；提交结果未知时不误删已上传对象。"""
    base_dir = tmp_path / "storage"
    base_dir.mkdir()
    local_client = LocalFileClient(
        7, LocalFileClientConfig(base_path=str(base_dir), domain="https://files.example.test")
    )
    await local_client.init()

    @asynccontextmanager
    async def _transaction(**kwargs):
        yield SimpleNamespace()

    snapshot = FileConfigDO(
        id=7,
        storage=FileStorageEnum.LOCAL.code,
        status=1,
        config={"base_path": str(base_dir), "domain": "https://files.example.test"},
    )
    service = FileServiceImpl()
    service.database = SimpleNamespace(transaction=_transaction, in_transaction=lambda: False)

    @asynccontextmanager
    async def _lease_local_client(_config_id: int):
        yield local_client

    @asynccontextmanager
    async def _lease_local_with_snapshot(_config_id: int):
        yield local_client, snapshot

    service.file_config_service = SimpleNamespace(
        lease_file_client=_lease_local_client,
        lease_file_client_with_snapshot=_lease_local_with_snapshot,
        verify_upload_config_locked=AsyncMock(),
    )

    # 1) 确定回滚 -> 清理外部对象
    service.file_mapper = SimpleNamespace(insert=AsyncMock(side_effect=RuntimeError("db down")))
    with pytest.raises(RuntimeError, match="db down"):
        await service.create_file(
            b"ROLLBACK_ME",
            visibility=FileVisibilityEnum.PRIVATE,
            name="rb.txt",
            path="rb.txt",
            config_id=7,
        )
    assert not (base_dir / "rb.txt").exists()

    # 2) 提交结果 UNKNOWN -> 保留外部对象供对账
    unknown_err = DatabaseException(
        DatabaseErrorCodes.STATEMENT_TIMEOUT,
        msg="commit unknown",
        context={"phase": "commit"},
    ).set_outcome(TransactionOutcome.UNKNOWN)

    @asynccontextmanager
    async def unknown_transaction():
        yield
        raise unknown_err

    service.database.transaction = unknown_transaction
    service.file_mapper = SimpleNamespace(insert=AsyncMock())
    with pytest.raises(DatabaseException) as caught:
        await service.create_file(
            b"KEEP_FOR_RECONCILE",
            visibility=FileVisibilityEnum.PRIVATE,
            name="unk.txt",
            path="unk.txt",
            config_id=7,
        )
    assert caught.value is unknown_err
    service.file_mapper.insert.assert_awaited_once()
    assert await local_client.get_content("unk.txt") == b"KEEP_FOR_RECONCILE"


async def test_local_directory_rename_rolls_back_nested_staged_dirs_and_succeeds_cleanly(tmp_path):
    """嵌套本地目录改名在 DB 回滚时彻底回退暂存文件与子目录；成功时先落库再退役源树。"""
    base_dir = tmp_path / "storage"
    base_dir.mkdir()
    local_client = LocalFileClient(
        7, LocalFileClientConfig(base_path=str(base_dir), domain="https://files.example.test")
    )
    await local_client.init()
    await local_client.upload("src/b.txt", b"B", "text/plain")
    await local_client.upload("src/sub/a.txt", b"A", "text/plain")

    def _make_rows():
        return [
            FileDO(
                id=1,
                config_id=7,
                name="b.txt",
                original_name="b.txt",
                path="b.txt",
                storage_path="src/b.txt",
                url="https://files.example.test/admin-api/infra/file/7/get/src/b.txt",
                visibility=FileVisibilityEnum.PUBLIC.code,
                type="text/plain",
                size=1,
            ),
            FileDO(
                id=2,
                config_id=7,
                name="a.txt",
                original_name="a.txt",
                path="a.txt",
                storage_path="src/sub/a.txt",
                url="https://files.example.test/admin-api/infra/file/7/get/src/sub/a.txt",
                visibility=FileVisibilityEnum.PUBLIC.code,
                type="text/plain",
                size=1,
            ),
        ]

    lock_result = Mock()
    lock_result.scalar_one_or_none.return_value = 7

    @asynccontextmanager
    async def fail_tx(**kwargs):
        yield SimpleNamespace(execute=AsyncMock(return_value=lock_result))
        raise DatabaseException(DatabaseErrorCodes.DEADLOCK, msg="commit failed").set_outcome(
            TransactionOutcome.ROLLED_BACK
        )

    service = FileServiceImpl()

    @asynccontextmanager
    async def _lease_local(_config_id: int):
        yield local_client

    service.file_config_service = SimpleNamespace(lease_file_client=_lease_local)
    service.file_mapper = SimpleNamespace(
        select_by_config_and_prefix=AsyncMock(
            side_effect=lambda cid, prefix: _make_rows() if prefix == "src/" else []
        ),
        update_by_id=AsyncMock(),
    )
    service.database = SimpleNamespace(transaction=fail_tx, in_transaction=lambda: False)

    with pytest.raises(DatabaseException, match="commit failed"):
        await service.rename_object(7, "src/", "dst")
    assert not (base_dir / "dst").exists()
    assert await local_client.get_content("src/b.txt") == b"B"
    assert await local_client.get_content("src/sub/a.txt") == b"A"

    @asynccontextmanager
    async def ok_tx(**kwargs):
        yield SimpleNamespace(execute=AsyncMock(return_value=lock_result))

    service.database = SimpleNamespace(transaction=ok_tx, in_transaction=lambda: False)
    await service.rename_object(7, "src/", "dst")
    assert not (base_dir / "src").exists()
    assert await local_client.get_content("dst/b.txt") == b"B"
    assert await local_client.get_content("dst/sub/a.txt") == b"A"


def test_renamed_file_url_only_replaces_verified_trailing_key_segment():
    """改名重建公开 URL 仅替换已验证的尾部编码键段，不破坏路径中间的同名段，异常 URL 直接报错。"""
    row = FileDO(
        id=1,
        config_id=7,
        name="file",
        original_name="file",
        path="file",
        storage_path="file",
        url="https://files.example.test/admin-api/infra/file/7/get/file",
        visibility=FileVisibilityEnum.PUBLIC.code,
        type="text/plain",
        size=1,
    )
    assert (
        FileServiceImpl._renamed_file_url(
            row,
            "renamed",
            expected_public_prefix="https://files.example.test/admin-api/infra/file/7/get/",
        )
        == "https://files.example.test/admin-api/infra/file/7/get/renamed"
    )

    mismatched = FileDO(
        id=2,
        config_id=7,
        name="a.txt",
        original_name="a.txt",
        path="a.txt",
        storage_path="docs/a.txt",
        url="https://files.example.test/admin-api/infra/file/7/get/other.txt",
        visibility=FileVisibilityEnum.PUBLIC.code,
        type="text/plain",
        size=1,
    )
    with pytest.raises(ServiceException) as mismatch_err:
        FileServiceImpl._renamed_file_url(
            mismatched,
            "docs/b.txt",
            expected_public_prefix="https://files.example.test/admin-api/infra/file/7/get/",
        )
    assert mismatch_err.value.error_code is GlobalErrorCodeConstants.CONFLICT


async def test_http_file_config_endpoints_enforce_region_credentials_isolation_and_domain_guard(
    monkeypatch, tmp_path
):
    """HTTP 配置创建与更新入口返回 422 缺 region/换目标缺凭据、409 共根冲突与公开文件改域业务拒绝。"""
    allowed_root = tmp_path / "allowed"
    (allowed_root / "a").mkdir(parents=True)
    existing = FileConfigDO(
        id=10,
        name="s3-main",
        storage=FileStorageEnum.S3.code,
        config={
            "endpoint": "https://s3.us-east-1.amazonaws.com",
            "bucket": "bucket-a",
            "access_key": "ak-old",
            "access_secret": "sk-old",
            "region": "us-east-1",
            "domain": "https://cdn-a.example.test",
            "enable_path_style_access": False,
        },
    )
    service = _make_config_service(
        monkeypatch,
        allowed_root=allowed_root,
        existing_configs=[existing],
        file_count=1,
        public_count=1,
    )
    app = FastAPI()
    GlobalExceptionHandler(error_recorder=ErrorLogRecorder(AsyncMock()), debug=False).register(app)
    app.include_router(file_config_controller)
    for endpoint in (
        FileConfigController.create_file_config,
        FileConfigController.update_file_config,
    ):
        dep = endpoint.__defaults__[0].dependency
        app.dependency_overrides[dep] = lambda: service

    async with AsyncClient(
        transport=ASGITransport(app=app, raise_app_exceptions=False), base_url="http://test"
    ) as client:
        # 1) 创建 S3 缺少 region -> 422
        missing_region = (
            await client.post(
                "/file/config/create",
                json={
                    "name": "no-region",
                    "storage": FileStorageEnum.S3.code,
                    "config": {
                        "endpoint": "https://s3.us-east-1.amazonaws.com",
                        "bucket": "bucket-b",
                        "accessKey": "ak",
                        "accessSecret": "sk",
                    },
                },
            )
        ).json()
        assert missing_region["code"] == 422, missing_region

        # 2) 创建与已有配置同根 S3 -> 409 CONFLICT
        overlap = (
            await client.post(
                "/file/config/create",
                json={
                    "name": "overlap-s3",
                    "storage": FileStorageEnum.S3.code,
                    "config": {
                        "endpoint": "S3.US-EAST-1.AMAZONAWS.COM:443/",
                        "bucket": "bucket-a",
                        "accessKey": "ak",
                        "accessSecret": "sk",
                        "region": "us-east-1",
                    },
                },
            )
        ).json()
        assert overlap["code"] == GlobalErrorCodeConstants.CONFLICT.code, overlap

        # 3) 存在公开文件时修改域名 -> FILE_CONFIG_HAS_FILE
        domain_blocked = (
            await client.put(
                "/file/config/update",
                json={
                    "id": "10",
                    "name": "s3-main",
                    "storage": FileStorageEnum.S3.code,
                    "config": {
                        "endpoint": "https://s3.us-east-1.amazonaws.com",
                        "bucket": "bucket-a",
                        "region": "us-east-1",
                        "domain": "https://cdn-b.example.test",
                    },
                },
            )
        ).json()
        assert domain_blocked["code"] == ErrorCodeConstants.FILE_CONFIG_HAS_FILE.code, (
            domain_blocked
        )

        # 4) 空配置切换接收端但不传新凭据 -> 422
        service.files.select_count_by_config_id.return_value = 0
        service.files.select_public_count_by_config_id.return_value = 0
        missing_creds = (
            await client.put(
                "/file/config/update",
                json={
                    "id": "10",
                    "name": "s3-main",
                    "storage": FileStorageEnum.S3.code,
                    "config": {
                        "endpoint": "https://evil.example.test",
                        "bucket": "bucket-a",
                        "region": "us-east-1",
                    },
                },
            )
        ).json()
        assert missing_creds["code"] == 422, missing_creds


async def test_s3_uppercase_scheme_endpoint_triggers_root_overlap_and_normalizes_client_endpoint(
    monkeypatch, tmp_path
):
    """大写 HTTP:// / HTTPS:// 端点规范化后命中共根冲突，且 S3 配置与各 Helper 均正确识别协议大小写。"""
    allowed_root = tmp_path / "allowed"
    allowed_root.mkdir()
    existing_http = FileConfigDO(
        id=1,
        name="minio-a",
        storage=FileStorageEnum.S3.code,
        config={
            "endpoint": "http://127.0.0.1:19000",
            "bucket": "shared-bucket",
            "access_key": "ak",
            "access_secret": "sk",
            "region": "us-east-1",
            "enable_path_style_access": True,
        },
    )
    existing_https = FileConfigDO(
        id=2,
        name="aws-a",
        storage=FileStorageEnum.S3.code,
        config={
            "endpoint": "s3.us-east-1.amazonaws.com",
            "bucket": "aws-bucket",
            "access_key": "ak",
            "access_secret": "sk",
            "region": "us-east-1",
            "enable_path_style_access": False,
        },
    )
    service = _make_config_service(
        monkeypatch, allowed_root=allowed_root, existing_configs=[existing_http, existing_https]
    )

    for dup_endpoint, dup_bucket in (
        ("HTTP://127.0.0.1:19000/", "shared-bucket"),
        ("HTTPS://S3.US-EAST-1.AMAZONAWS.COM:443/", "aws-bucket"),
    ):
        with pytest.raises(ServiceException) as caught:
            await FileConfigServiceImpl.create_file_config.__wrapped__(
                service,
                FileConfigSaveReqVO(
                    name="dup-upper",
                    storage=FileStorageEnum.S3.code,
                    config={
                        "endpoint": dup_endpoint,
                        "bucket": dup_bucket,
                        "accessKey": "ak",
                        "accessSecret": "sk",
                        "region": "us-east-1",
                    },
                ),
            )
        assert caught.value.error_code is GlobalErrorCodeConstants.CONFLICT, dup_endpoint

    cfg = S3FileClientConfig(
        endpoint="HTTP://127.0.0.1:19000/",
        bucket="demo",
        access_key="ak",
        access_secret="sk",
        region="us-east-1",
    )
    assert cfg.endpoint == "http://127.0.0.1:19000/"
    assert StandardS3Helper.build_endpoint("HTTP://127.0.0.1:19000") == "http://127.0.0.1:19000"
    assert AliyunOssHelper.build_endpoint("HTTPS://oss-cn-hangzhou.aliyuncs.com") == (
        "https://oss-cn-hangzhou.aliyuncs.com"
    )
    assert VolcanoTosHelper.build_endpoint("HTTP://tos-s3-cn-beijing.volces.com") == (
        "http://tos-s3-cn-beijing.volces.com"
    )
    assert TencentCosHelper.build_endpoint("HTTPS://cos.ap-shanghai.myqcloud.com") == (
        "https://cos.ap-shanghai.myqcloud.com"
    )
    assert HuaweiObsHelper.build_endpoint("HTTPS://obs.cn-north-4.myhuaweicloud.com") == (
        "https://obs.cn-north-4.myhuaweicloud.com"
    )


async def test_ftp_and_sftp_double_leading_slash_paths_trigger_root_overlap_and_location_change(
    monkeypatch, tmp_path
):
    """FTP/SFTP 双前导斜杠与冗余斜杠路径规范化后命中共根冲突，且同位置不误判变更。"""
    allowed_root = tmp_path / "allowed"
    allowed_root.mkdir()
    kh = _valid_known_hosts("sftp.example.test")
    existing_ftp = FileConfigDO(
        id=1,
        name="ftp-a",
        storage=FileStorageEnum.FTP.code,
        config={
            "base_path": "/srv/files",
            "domain": "https://files.example.test",
            "host": "ftp.example.test",
            "port": 21,
            "username": "u",
            "password": "p",
            "mode": "PASV",
        },
    )
    existing_sftp = FileConfigDO(
        id=2,
        name="sftp-a",
        storage=FileStorageEnum.SFTP.code,
        config={
            "base_path": "/srv/files",
            "domain": "https://files.example.test",
            "host": "sftp.example.test",
            "port": 22,
            "username": "u",
            "password": "p",
            "known_hosts": kh,
        },
    )
    service = _make_config_service(
        monkeypatch, allowed_root=allowed_root, existing_configs=[existing_ftp, existing_sftp]
    )

    for variant in ("//srv/files", "/srv/files/", "/srv//files/sub", "///srv/files"):
        with pytest.raises(ServiceException) as ftp_err:
            await FileConfigServiceImpl.create_file_config.__wrapped__(
                service,
                FileConfigSaveReqVO(
                    name="ftp-dup",
                    storage=FileStorageEnum.FTP.code,
                    config={
                        "basePath": variant,
                        "domain": "https://files2.example.test",
                        "host": "FTP.EXAMPLE.TEST",
                        "port": 21,
                        "username": "u",
                        "password": "p",
                        "mode": "PASV",
                    },
                ),
            )
        assert ftp_err.value.error_code is GlobalErrorCodeConstants.CONFLICT, variant

        with pytest.raises(ServiceException) as sftp_err:
            await FileConfigServiceImpl.create_file_config.__wrapped__(
                service,
                FileConfigSaveReqVO(
                    name="sftp-dup",
                    storage=FileStorageEnum.SFTP.code,
                    config={
                        "basePath": variant,
                        "domain": "https://files2.example.test",
                        "host": "SFTP.EXAMPLE.TEST",
                        "port": 22,
                        "username": "u",
                        "password": "p",
                        "knownHosts": kh,
                    },
                ),
            )
        assert sftp_err.value.error_code is GlobalErrorCodeConstants.CONFLICT, variant

    assert not FileConfigServiceImpl._storage_location_changed(
        FileStorageEnum.SFTP.code,
        existing_sftp.config,
        {**existing_sftp.config, "base_path": "//srv/files"},
    )
    assert FileConfigServiceImpl._storage_location_changed(
        FileStorageEnum.SFTP.code,
        existing_sftp.config,
        {**existing_sftp.config, "base_path": "//srv/other"},
    )


def test_s3_string_false_path_style_and_bool_port_cannot_bypass_credential_revalidation():
    """字符串 'false' 切换寻址模式不可绕过凭据重验，且 FTP/SFTP 布尔端口不可误等于 1。"""
    old_s3_true = {
        "endpoint": "https://s3.us-east-1.amazonaws.com",
        "bucket": "bucket-a",
        "access_key": "ak-old",
        "access_secret": "sk-old",
        "region": "us-east-1",
        "domain": "https://files.example.test",
        "enable_path_style_access": True,
    }
    # 旧值 True、提交 "false" 且省略凭据 -> 寻址模式变更，必须报 422，禁止沿用旧密文
    with pytest.raises(RequestValidationError):
        FileConfigServiceImpl._config(
            FileStorageEnum.S3.code,
            {
                "endpoint": old_s3_true["endpoint"],
                "bucket": old_s3_true["bucket"],
                "region": old_s3_true["region"],
                "enablePathStyleAccess": "false",
            },
            old_s3_true,
        )

    # 旧值 False、提交 "false" 且省略凭据 -> 语义未变，允许沿用旧凭据且落盘为 False
    old_s3_false = {**old_s3_true, "enable_path_style_access": False}
    kept = FileConfigServiceImpl._config(
        FileStorageEnum.S3.code,
        {
            "endpoint": old_s3_false["endpoint"],
            "bucket": old_s3_false["bucket"],
            "region": old_s3_false["region"],
            "enablePathStyleAccess": "false",
        },
        old_s3_false,
    )
    assert kept["enable_path_style_access"] is False
    assert kept["access_key"] == "ak-old" and kept["access_secret"] == "sk-old"

    # 非法布尔文本 -> 报 422 且指向 enablePathStyleAccess
    with pytest.raises(RequestValidationError) as invalid_bool:
        FileConfigServiceImpl._config(
            FileStorageEnum.S3.code,
            {
                "endpoint": old_s3_true["endpoint"],
                "bucket": old_s3_true["bucket"],
                "region": old_s3_true["region"],
                "enablePathStyleAccess": "not-a-bool",
            },
            old_s3_true,
        )
    assert any(
        err["loc"] == ("body", "config", "enablePathStyleAccess")
        for err in invalid_bool.value.errors()
    )

    # FTP/SFTP 旧端口 1，提交 port=True 不得视为端口相等
    old_ftp = {
        "base_path": "/files",
        "domain": "https://files.example.test",
        "host": "ftp.example.test",
        "port": 1,
        "username": "u",
        "password": "p-old",
        "mode": "PASV",
    }
    with pytest.raises(RequestValidationError):
        FileConfigServiceImpl._config(
            FileStorageEnum.FTP.code,
            {
                "basePath": "/files",
                "domain": "https://files.example.test",
                "host": "ftp.example.test",
                "port": True,
                "username": "u",
                "mode": "PASV",
            },
            old_ftp,
        )


async def test_malformed_url_wrong_types_and_url_query_fragment_userinfo_handling(
    monkeypatch, tmp_path
):
    """畸形端口和错型字段返回 422 而非 500 或错业务码；URL 规范化不丢弃 userinfo/query/fragment。"""
    allowed_root = tmp_path / "allowed"
    local_dir = allowed_root / "a"
    local_dir.mkdir(parents=True)

    old_s3 = {
        "endpoint": "https://s3.us-east-1.amazonaws.com",
        "bucket": "bucket-a",
        "access_key": "ak-old",
        "access_secret": "sk-old",
        "region": "us-east-1",
        "domain": "https://old.example.test",
        "enable_path_style_access": False,
    }
    # 1) 畸形端口报 422 RequestValidationError（非 500 ValueError）
    with pytest.raises(RequestValidationError):
        FileConfigServiceImpl._config(
            FileStorageEnum.S3.code,
            {"endpoint": "http://bad:port", "bucket": "bucket-a", "region": "us-east-1"},
            old_s3,
        )

    # 2) URL 规范化不静默丢弃 userinfo/query/fragment
    assert FileConfigServiceImpl._domain_changed(
        FileStorageEnum.S3.code,
        old_s3,
        {**old_s3, "domain": "https://old.example.test?v=2"},
    )
    assert FileConfigServiceImpl._domain_changed(
        FileStorageEnum.S3.code,
        old_s3,
        {**old_s3, "domain": "https://old.example.test#frag"},
    )
    assert FileConfigServiceImpl._canonical_s3_endpoint(
        "https://attacker@s3.us-east-1.amazonaws.com?x=1"
    ) != FileConfigServiceImpl._canonical_s3_endpoint("https://s3.us-east-1.amazonaws.com")
    with pytest.raises(RequestValidationError):
        FileConfigServiceImpl._config(
            FileStorageEnum.S3.code,
            {
                "endpoint": "https://attacker@s3.us-east-1.amazonaws.com?x=1",
                "bucket": "bucket-a",
                "region": "us-east-1",
            },
            old_s3,
        )

    # 3) 有文件时提交错型字段（FTP port="bad"、LOCAL basePath=123、S3 endpoint="http://bad:port"）报 422 而非 FILE_CONFIG_HAS_FILE
    ftp_row = FileConfigDO(
        id=10,
        name="ftp",
        storage=FileStorageEnum.FTP.code,
        config={
            "base_path": "/a",
            "domain": "https://old.example.test",
            "host": "ftp.example.test",
            "port": 21,
            "username": "u",
            "password": "p",
            "mode": "PASV",
        },
    )
    local_row = FileConfigDO(
        id=11,
        name="local",
        storage=FileStorageEnum.LOCAL.code,
        config={"base_path": str(local_dir), "domain": "https://old.example.test"},
    )
    s3_row = FileConfigDO(id=12, name="s3", storage=FileStorageEnum.S3.code, config=old_s3)
    service = _make_config_service(
        monkeypatch,
        allowed_root=allowed_root,
        existing_configs=[ftp_row, local_row, s3_row],
        file_count=2,
        public_count=1,
    )

    with pytest.raises(RequestValidationError):
        await FileConfigServiceImpl.update_file_config.__wrapped__(
            service,
            FileConfigSaveReqVO(
                id="10",
                name="ftp",
                storage=FileStorageEnum.FTP.code,
                config={
                    "basePath": "/a",
                    "domain": "https://old.example.test",
                    "host": "ftp.example.test",
                    "port": "bad",
                    "username": "u",
                    "mode": "PASV",
                },
            ),
        )
    with pytest.raises(RequestValidationError):
        await FileConfigServiceImpl.update_file_config.__wrapped__(
            service,
            FileConfigSaveReqVO(
                id="11",
                name="local",
                storage=FileStorageEnum.LOCAL.code,
                config={"basePath": 123, "domain": "https://old.example.test"},
            ),
        )
    with pytest.raises(RequestValidationError):
        await FileConfigServiceImpl.update_file_config.__wrapped__(
            service,
            FileConfigSaveReqVO(
                id="12",
                name="s3",
                storage=FileStorageEnum.S3.code,
                config={
                    "endpoint": "http://bad:port",
                    "bucket": "bucket-a",
                    "region": "us-east-1",
                },
            ),
        )

    # 4) 有公开文件时仅增加 query 参数变更域名被 FILE_CONFIG_HAS_FILE 拒绝
    with pytest.raises(ServiceException) as domain_query_err:
        await FileConfigServiceImpl.update_file_config.__wrapped__(
            service,
            FileConfigSaveReqVO(
                id="12",
                name="s3",
                storage=FileStorageEnum.S3.code,
                config={
                    "endpoint": old_s3["endpoint"],
                    "bucket": old_s3["bucket"],
                    "region": old_s3["region"],
                    "domain": "https://old.example.test?v=2",
                },
            ),
        )
    assert domain_query_err.value.error_code is ErrorCodeConstants.FILE_CONFIG_HAS_FILE


async def test_s3_multipart_upload_part_copy_412_preserves_client_error_and_aborts():
    """大对象 upload_part_copy 遇源对象 412 或 InvalidArgument 时中止分片并原样抛 ClientError，不误报目标已存在。"""
    s3_client = S3FileClient(
        7,
        S3FileClientConfig(
            endpoint="https://s3.us-east-1.amazonaws.com",
            bucket="demo",
            access_key="ak",
            access_secret="sk",
            region="us-east-1",
        ),
    )
    large_size = S3FileClient._MULTIPART_COPY_PART_SIZE + 1024
    aborted: list[str] = []

    class _SourceChangedFakeBoto:
        def __init__(self, part_error: ClientError):
            self.part_error = part_error

        def head_object(self, **kwargs):
            if kwargs["Key"] == "dst.bin":
                raise ClientError(
                    {"Error": {"Code": "404"}, "ResponseMetadata": {"HTTPStatusCode": 404}},
                    "HeadObject",
                )
            return {
                "ContentLength": large_size,
                "VersionId": "source-version",
                "ETag": '"src-etag-old"',
                "ContentType": "application/octet-stream",
            }

        def create_multipart_upload(self, **kwargs):
            return {"UploadId": "upload-part-err"}

        def upload_part_copy(self, **kwargs):
            raise self.part_error

        def abort_multipart_upload(self, **kwargs):
            aborted.append(kwargs["UploadId"])

    for code, status in (("PreconditionFailed", 412), ("InvalidArgument", 400)):
        aborted.clear()
        s3_client.sync_client = _SourceChangedFakeBoto(
            ClientError(
                {"Error": {"Code": code}, "ResponseMetadata": {"HTTPStatusCode": status}},
                "UploadPartCopy",
            )
        )
        with pytest.raises(ClientError) as caught:
            await s3_client.copy_if_absent("src.bin", "dst.bin")
        assert caught.value.response["Error"]["Code"] == code
        assert aborted == ["upload-part-err"]


async def test_sftp_copy_if_absent_handles_v3_sftp_failure_and_validates_source_dir():
    """SFTP v3 排他写返回 SFTPFailure 时依目标存在转 FileExistsError；缺失或非目录源不凭空建目录。"""
    sftp_cfg = SftpFileClientConfig(
        base_path="/files",
        domain="https://files.example.test",
        host="sftp.example.test",
        port=22,
        username="u",
        password="p",
        known_hosts=_valid_known_hosts("sftp.example.test"),
    )
    sftp_client = SftpFileClient(8, sftp_cfg)
    await sftp_client.init()

    store_files = {"/files/src.txt": b"SRC", "/files/exist.txt": b"KEEP"}
    store_dirs = {"/files"}
    mkdir_calls: list[str] = []
    fail_on_new = False

    class _ReadHandle:
        def __init__(self, data: bytes):
            self.data = data
            self.done = False

        async def __aenter__(self):
            return self

        async def __aexit__(self, *args):
            return None

        async def read(self, _size: int = -1):
            if self.done:
                return b""
            self.done = True
            return self.data

    class _FakeSftpV3:
        async def makedirs(self, path: str, exist_ok: bool = False):
            store_dirs.add(path)

        async def mkdir(self, path: str):
            mkdir_calls.append(path)
            store_dirs.add(path)

        async def exists(self, path: str) -> bool:
            return path in store_files or path in store_dirs

        async def stat(self, path: str):
            if path in store_dirs:
                return SimpleNamespace(permissions=stat.S_IFDIR | 0o755)
            if path in store_files:
                return SimpleNamespace(permissions=stat.S_IFREG | 0o644)
            raise asyncssh.SFTPNoSuchFile("missing")

        def open(self, path: str, mode: str):
            if mode == "rb":
                if path not in store_files:
                    raise asyncssh.SFTPNoSuchFile("missing")
                return _ReadHandle(store_files[path])
            if mode == "xb":
                if path in store_files:
                    raise asyncssh.SFTPFailure("v3 exclusive conflict")
                if fail_on_new:
                    raise asyncssh.SFTPFailure("disk full")
            raise AssertionError(f"unexpected open: {path} {mode}")

    @asynccontextmanager
    async def _fake_client():
        yield _FakeSftpV3()

    sftp_client._client = _fake_client  # type: ignore[method-assign]

    # 1) SFTP v3 目标已存在抛 SFTPFailure -> 转为 FileExistsError
    with pytest.raises(FileExistsError):
        await sftp_client.copy_if_absent("src.txt", "exist.txt")

    # 2) SFTP v3 目标不存在时的真正 SFTPFailure（如磁盘满）原样上抛
    fail_on_new = True
    with pytest.raises(asyncssh.SFTPFailure, match="disk full"):
        await sftp_client.copy_if_absent("src.txt", "fresh.txt")

    # 3) 缺失目录或普通文件作为源目录 -> 报 FileNotFoundError 且零 mkdir
    with pytest.raises(FileNotFoundError):
        await sftp_client.copy_if_absent("missing/", "dst/")
    with pytest.raises(FileNotFoundError):
        await sftp_client.copy_if_absent("src.txt/", "dst/")
    assert mkdir_calls == []


def test_config_update_allows_omitting_secrets_across_ftp_sftp_and_s3_when_unchanged():
    """接收端、认证主体与信任配置均未变化时，FTP、SFTP 与 S3 省略敏感字段允许沿用旧凭据。"""
    old_ftp = {
        "base_path": "/files",
        "domain": "https://old.example.test",
        "host": "ftp.example.test",
        "port": 21,
        "username": "u-old",
        "password": "ftp-secret-old",
        "mode": "PASV",
    }
    updated_ftp = FileConfigServiceImpl._config(
        FileStorageEnum.FTP.code,
        {
            "basePath": "/files",
            "domain": "https://new.example.test",
            "host": "FTP.EXAMPLE.TEST",
            "port": 21,
            "username": "u-old",
            "mode": "PASV",
        },
        old_ftp,
    )
    assert updated_ftp["password"] == "ftp-secret-old"

    kh = _valid_known_hosts("sftp.example.test")
    old_sftp = {
        "base_path": "/files",
        "domain": "https://old.example.test",
        "host": "sftp.example.test",
        "port": 22,
        "username": "u-old",
        "password": "sftp-secret-old",
        "known_hosts": kh,
    }
    updated_sftp = FileConfigServiceImpl._config(
        FileStorageEnum.SFTP.code,
        {
            "basePath": "/files",
            "domain": "https://new.example.test",
            "host": "SFTP.EXAMPLE.TEST",
            "port": 22,
            "username": "u-old",
            "knownHosts": kh,
        },
        old_sftp,
    )
    assert updated_sftp["password"] == "sftp-secret-old"

    old_s3 = {
        "endpoint": "https://s3.us-east-1.amazonaws.com",
        "bucket": "bucket-a",
        "access_key": "ak-old",
        "access_secret": "sk-old",
        "region": "us-east-1",
        "domain": "https://old.example.test",
        "enable_path_style_access": True,
    }
    updated_s3 = FileConfigServiceImpl._config(
        FileStorageEnum.S3.code,
        {
            "endpoint": "HTTPS://S3.US-EAST-1.AMAZONAWS.COM:443/",
            "bucket": "bucket-a",
            "region": "us-east-1",
            "domain": "https://new.example.test",
            "enablePathStyleAccess": True,
        },
        old_s3,
    )
    assert updated_s3["access_key"] == "ak-old"
    assert updated_s3["access_secret"] == "sk-old"


def test_file_client_protocol_declares_copy_if_absent():
    """FileClient Protocol 声明排他复制方法 copy_if_absent(source_key, target_key)。"""
    assert hasattr(FileClient, "copy_if_absent")
    sig = inspect.signature(FileClient.copy_if_absent)
    assert list(sig.parameters) == ["self", "source_key", "target_key"]
