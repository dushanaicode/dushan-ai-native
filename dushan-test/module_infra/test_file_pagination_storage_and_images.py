"""文件续页、对象存储参数校验、图片准入、路径重建与首次上传配置锁定的回归测试。"""

from __future__ import annotations

import asyncio
import base64
import inspect
from contextlib import asynccontextmanager
from datetime import UTC, datetime
from io import BytesIO
from types import SimpleNamespace
from unittest.mock import AsyncMock

import pytest
from fastapi import UploadFile
from loguru import logger
from pydantic import ValidationError
from sqlalchemy.ext.asyncio import create_async_engine
from starlette.datastructures import Headers

from fixtures.config_factory import ConfigFactory
from framework.common.exception import (
    GlobalErrorCodeConstants,
    IllegalArgumentException,
    ServiceException,
)
from framework.common.page import PageSettings
from framework.starter_database.config.database_settings import DatabaseSettings
from framework.starter_database.pagination.sql_paginator import SqlPaginator
from framework.starter_database.session.session_provider import SessionProvider
from framework.starter_di.public import ApplicationContext
from framework.starter_web.config.response_settings import ResponseSettings
from framework.starter_web.public import FileResult
from module_infra.config.file_storage_settings import FileStorageSettings
from module_infra.controller.admin.file.file_controller import FileController
from module_infra.controller.admin.file.vo.config.file_config_save_req_vo import (
    FileConfigSaveReqVO,
)
from module_infra.controller.admin.file.vo.file.file_delete_by_keys_req_vo import (
    FileDeleteByKeysReqVO,
)
from module_infra.controller.admin.file.vo.file.file_list_objects_req_vo import (
    FileListObjectsReqVO,
)
from module_infra.dal.dataobject.file.file_config_do import FileConfigDO
from module_infra.dal.dataobject.file.file_content_do import FileContentDO
from module_infra.dal.dataobject.file.file_do import FileDO
from module_infra.dal.mapper.file.file_config_mapper import FileConfigMapper
from module_infra.dal.mapper.file.file_content_mapper import FileContentMapper
from module_infra.dal.mapper.file.file_mapper import FileMapper
from module_infra.definitions.constants.error_code_constants import ErrorCodeConstants
from module_infra.definitions.enums.file.file_upload_usage_enum import FileUploadUsageEnum
from module_infra.definitions.enums.file.file_visibility_enum import FileVisibilityEnum
from module_infra.framework.file.core.client.file_client_factory import FileClientFactory
from module_infra.framework.file.core.client.local.local_file_client import LocalFileClient
from module_infra.framework.file.core.client.local.local_file_client_config import (
    LocalFileClientConfig,
)
from module_infra.framework.file.core.client.s3.aliyun.aliyun_oss_helper import AliyunOssHelper
from module_infra.framework.file.core.client.s3.hwclouds.huawei_obs_helper import HuaweiObsHelper
from module_infra.framework.file.core.client.s3.myqcloud.tencent_cos_helper import TencentCosHelper
from module_infra.framework.file.core.client.s3.s3_file_client import S3FileClient
from module_infra.framework.file.core.client.s3.s3_file_client_config import S3FileClientConfig
from module_infra.framework.file.core.client.s3.s3_service_factory import S3ServiceFactory
from module_infra.framework.file.core.client.s3.standard_s3_helper import StandardS3Helper
from module_infra.framework.file.core.client.s3.volces.volcano_tos_helper import VolcanoTosHelper
from module_infra.framework.file.core.enums.file_storage_enum import FileStorageEnum
from module_infra.framework.file.core.utils.file_type_utils import FileTypeUtils
from module_infra.service.file.file_config_service_impl import FileConfigServiceImpl
from module_infra.service.file.file_service_impl import FileServiceImpl

pytestmark = pytest.mark.unit

PNG_BYTES = base64.b64decode(
    "iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAQAAAC1HAwCAAAAC0lEQVR42mP8/x8AAwMCAO+jRZkAAAAASUVORK5CYII="
)


def _utc_now() -> datetime:
    return datetime.now(UTC).replace(tzinfo=None)


async def _create_sqlite_file_stack(tmp_path, monkeypatch):
    """构建真实 SQLite 持久化环境（FileConfig + File + FileContent + Local/DB 客户端）。"""
    db_file = (tmp_path / "file_stack.sqlite").as_posix()
    url = f"sqlite+aiosqlite:///{db_file}"
    values = ConfigFactory.values()
    models_cfg = values["config"]["models"]
    db_settings = DatabaseSettings.model_validate(
        {
            **models_cfg["database"],
            "enabled": True,
            "health_check_enabled": False,
            "slow_query_enabled": False,
            "id_strategy": "snowflake",
            "snowflake_machine_id": 927,
            "sources": [
                {
                    "name": "primary",
                    "url": url,
                    "role": "primary",
                    "weight": 100,
                    "pool": None,
                    "tls": None,
                }
            ],
        }
    )
    page_settings = PageSettings.model_validate(values["page"])
    schema_engine = create_async_engine(url)
    try:
        async with schema_engine.begin() as conn:
            for model_cls in (FileConfigDO, FileDO, FileContentDO):
                await conn.run_sync(model_cls.__table__.create)
    finally:
        await schema_engine.dispose()

    database = SessionProvider(db_settings)
    await database.open()
    paginator = SqlPaginator(page_settings)

    def _wire(cls):
        instance = cls()
        instance.session_provider = database
        instance.paginator = paginator
        return instance

    config_mapper = _wire(FileConfigMapper)
    file_mapper = _wire(FileMapper)
    content_mapper = _wire(FileContentMapper)

    factory = FileClientFactory()
    factory.contents = content_mapper

    allowed_root = tmp_path / "allowed"
    allowed_root.mkdir()
    config_service = FileConfigServiceImpl()
    config_service.mapper = config_mapper
    config_service.files = file_mapper
    config_service.factory = factory
    config_service.database = database
    config_service.storage_settings = FileStorageSettings(local_root_dir=allowed_root.as_posix())

    file_service = FileServiceImpl()
    file_service.file_mapper = file_mapper
    file_service.file_config_service = config_service
    file_service.database = database

    monkeypatch.setattr(ApplicationContext, "lookup", lambda _: database)

    return SimpleNamespace(
        allowed_root=allowed_root,
        database=database,
        factory=factory,
        config_mapper=config_mapper,
        file_mapper=file_mapper,
        content_mapper=content_mapper,
        config_service=config_service,
        file_service=file_service,
    )


# ---------------------------------------------------------------------------
# 1. 统一上传内容与登记校验（伪图片拒认、显式图片 type_hint 核魔数、大小限制）
# ---------------------------------------------------------------------------


def test_file_type_utils_never_infers_image_mime_from_extension_without_magic_bytes():
    """未知内容带图片扩展名时，禁止按扩展名推断为任意 image/* 类型。"""
    payload = b"<html><script>alert(1)</script></html>"
    for fake_name in ("evil.png", "evil.jpg", "evil.gif", "evil.webp", "evil.svg", "evil.bmp"):
        detected = FileTypeUtils.get_mime_type(payload, fake_name)
        assert not detected.startswith("image/"), (fake_name, detected)
        assert detected == "application/octet-stream"
    assert FileTypeUtils.get_mime_type(b"plain text", "note.txt") == "text/plain"
    assert FileTypeUtils.get_mime_type(PNG_BYTES, "renamed.txt") == "image/png"


async def test_general_upload_fake_image_and_forged_type_hint_cannot_pass_public_image_check(
    tmp_path,
    monkeypatch,
):
    """通用上传伪图片不可登记为图片且不可通过公开图片准入；伪造 image/* type_hint 直接拒绝。"""
    env = await _create_sqlite_file_stack(tmp_path, monkeypatch)
    storage_dir = env.allowed_root / "uploads"
    storage_dir.mkdir()
    try:
        with env.database.scope():
            cfg_id = await env.config_service.create_file_config(
                FileConfigSaveReqVO(
                    name="本地主存储",
                    storage=FileStorageEnum.LOCAL.code,
                    config={
                        "basePath": storage_dir.as_posix(),
                        "domain": "https://files.example.test",
                    },
                )
            )
            await env.config_service.update_file_config_master(cfg_id)

            # 1) 通用上传 HTML 伪装为 .png
            fake_upload = UploadFile(
                BytesIO(b"<html>fake-image</html>"),
                filename="fake.png",
                headers=Headers({"content-type": "image/png"}),
            )
            fake_resp = await FileController.upload_file(
                file=fake_upload,
                visibility=FileVisibilityEnum.PUBLIC,
                directory="public",
                config_id=cfg_id,
                file_service=env.file_service,
            )
            fake_url = fake_resp.data
            row = await env.file_mapper.select_by_url(fake_url)
            assert row is not None
            assert row.type == "application/octet-stream"
            assert await env.file_service.is_public_image_url(fake_url) is False

            # 2) 直接以显式 image/* type_hint 传入伪图片内容，立即拒绝
            with pytest.raises(ServiceException) as forged_err:
                await env.file_service.create_file(
                    content=b"not-really-png",
                    visibility=FileVisibilityEnum.PUBLIC,
                    name="spoof.png",
                    type_hint="image/png",
                    config_id=cfg_id,
                )
            assert forged_err.value.error_code is ErrorCodeConstants.FILE_UPLOAD_TYPE_NOT_ALLOWED

            # 2.5) 大写/带参数的合法图片 type_hint 规范化存储为小写主类型，可通过公开图片准入
            upper_hint_url = await env.file_service.create_file(
                content=PNG_BYTES,
                visibility=FileVisibilityEnum.PUBLIC,
                name="upper.png",
                type_hint="IMAGE/PNG; charset=binary",
                config_id=cfg_id,
            )
            upper_row = await env.file_mapper.select_by_url(upper_hint_url)
            assert upper_row is not None
            assert upper_row.type == "image/png"
            assert await env.file_service.is_public_image_url(upper_hint_url) is True

            # 3) 超出 2 MiB 的真公开 PNG 不得通过头像/公开素材图片大小准入
            oversized_png = PNG_BYTES + b"\x00" * (FileUploadUsageEnum.AVATAR.max_size + 1)
            big_url = await env.file_service.create_file(
                content=oversized_png,
                visibility=FileVisibilityEnum.PUBLIC,
                name="big.png",
                config_id=cfg_id,
            )
            assert await env.file_service.is_public_image_url(big_url) is False

            # 4) 通用上传读取超过单文件上限直接拒绝，防止无界整读
            original_limit = FileServiceImpl.MAX_GENERAL_UPLOAD_SIZE
            FileServiceImpl.MAX_GENERAL_UPLOAD_SIZE = 128
            try:
                huge_upload = UploadFile(
                    BytesIO(b"x" * 200),
                    filename="huge.bin",
                )
                with pytest.raises(ServiceException) as size_err:
                    await FileController.upload_file(
                        file=huge_upload,
                        visibility=FileVisibilityEnum.PRIVATE,
                        directory=None,
                        config_id=cfg_id,
                        file_service=env.file_service,
                    )
                assert size_err.value.error_code is ErrorCodeConstants.FILE_UPLOAD_SIZE_EXCEEDED
            finally:
                FileServiceImpl.MAX_GENERAL_UPLOAD_SIZE = original_limit

            # 5) 读取非安全预览类型显式下发 attachment
            files_result = FileResult(
                ResponseSettings.model_validate(ConfigFactory.values()["response"])
            )

            @asynccontextmanager
            async def _scope(_name: str):
                yield

            read_resp = await FileController.get_file_content(
                config_id=cfg_id,
                path=row.storage_path,
                file_service=env.file_service,
                workloads=SimpleNamespace(scope=_scope),
                files=files_result,
            )
            assert read_resp.headers["content-disposition"].startswith("attachment;")
    finally:
        await env.factory.close_all_clients()
        await env.database.close()


# ---------------------------------------------------------------------------
# 2. 公开图片素材用途（等级图片选择公开素材，不放宽私有表单图和头像政策）
# ---------------------------------------------------------------------------


async def test_public_image_usage_registers_public_raster_without_relaxing_private_form_image(
    tmp_path,
    monkeypatch,
):
    """公开图片用途生成公开安全栅格图片并可通过公开图片准入；普通表单图片仍保持私有。"""
    assert hasattr(FileUploadUsageEnum, "PUBLIC_IMAGE")
    usage = FileUploadUsageEnum.PUBLIC_IMAGE
    assert usage.code == "public-image"
    assert usage.visibility is FileVisibilityEnum.PUBLIC
    assert usage.allowed_mime_types == ("image/png", "image/jpeg", "image/gif", "image/webp")
    assert usage.max_size == 2 * 1024 * 1024
    assert FileUploadUsageEnum.FORM_IMAGE.visibility is FileVisibilityEnum.PRIVATE

    env = await _create_sqlite_file_stack(tmp_path, monkeypatch)
    storage_dir = env.allowed_root / "level-assets"
    storage_dir.mkdir()
    try:
        with env.database.scope():
            cfg_id = await env.config_service.create_file_config(
                FileConfigSaveReqVO(
                    name="素材存储",
                    storage=FileStorageEnum.LOCAL.code,
                    config={
                        "basePath": storage_dir.as_posix(),
                        "domain": "https://files.example.test",
                    },
                )
            )
            await env.config_service.update_file_config_master(cfg_id)

            public_url = await env.file_service.create_business_file(
                content=PNG_BYTES,
                name="vip-icon.png",
                usage=FileUploadUsageEnum.PUBLIC_IMAGE,
            )
            assert f"/admin-api/infra/file/{cfg_id}/get/usage/public-image/" in public_url
            assert await env.file_service.is_public_image_url(public_url) is True

            # BMP 不属于安全栅格公开图片，拒绝
            with pytest.raises(ServiceException) as bmp_err:
                await env.file_service.create_business_file(
                    content=b"BM" + bytes(54),
                    name="vip.bmp",
                    usage=FileUploadUsageEnum.PUBLIC_IMAGE,
                )
            assert bmp_err.value.error_code is ErrorCodeConstants.FILE_UPLOAD_TYPE_NOT_ALLOWED

            # 私有表单图片仍走私有通道且不可通过公开图片准入
            private_url = await env.file_service.create_business_file(
                content=PNG_BYTES,
                name="internal.png",
                usage=FileUploadUsageEnum.FORM_IMAGE,
            )
            assert private_url.startswith(f"/admin-api/infra/file/private/{cfg_id}/")
            assert await env.file_service.is_public_image_url(private_url) is False
    finally:
        await env.factory.close_all_clients()
        await env.database.close()


# ---------------------------------------------------------------------------
# 3. 目录和搜索续页（S3 / Local / DB 跨页、1005 项千项跨页、按页查元数据、非法游标）
# ---------------------------------------------------------------------------


async def test_list_objects_request_and_s3_client_forward_continuation_marker_and_max_keys():
    """列举对象请求模型、S3 客户端与服务贯通 marker 与 max_keys，并只查询本页元数据。"""
    req = FileListObjectsReqVO(config_id="7", prefix="docs/", marker="tok-1", max_keys=50)
    assert req.marker == "tok-1"
    assert req.max_keys == 50
    assert FileListObjectsReqVO(config_id="7", marker="").marker is None

    with pytest.raises(ValidationError):
        FileListObjectsReqVO(config_id="7", marker="   ")
    with pytest.raises(ValidationError):
        FileListObjectsReqVO(config_id="7", max_keys=0)
    with pytest.raises(ValidationError):
        FileListObjectsReqVO(config_id="7", max_keys=1001)

    with pytest.raises(ValidationError):
        FileDeleteByKeysReqVO(config_id="7", keys=[f"k{i}.txt" for i in range(101)])

    s3_client = S3FileClient(
        7,
        S3FileClientConfig(
            endpoint="http://127.0.0.1:9000",
            bucket="demo",
            access_key="ak",
            access_secret="sk",
            region="us-east-1",
            enable_path_style_access=True,
        ),
    )
    seen_calls: list[dict] = []

    def _fake_list_v2(**kwargs):
        seen_calls.append(kwargs)
        token = kwargs.get("ContinuationToken")
        if token is None:
            return {
                "Contents": [
                    {
                        "Key": "docs/a.txt",
                        "Size": 1,
                        "LastModified": datetime(2026, 1, 1, tzinfo=UTC),
                    }
                ],
                "CommonPrefixes": [{"Prefix": "docs/sub/"}],
                "IsTruncated": True,
                "NextContinuationToken": "page-2-token",
            }
        assert token == "page-2-token"
        return {
            "Contents": [
                {"Key": "docs/b.txt", "Size": 2, "LastModified": datetime(2026, 1, 2, tzinfo=UTC)}
            ],
            "CommonPrefixes": [],
            "IsTruncated": False,
        }

    s3_client.sync_client = SimpleNamespace(list_objects_v2=_fake_list_v2)

    page1 = await s3_client.list_objects(prefix="docs/", delimiter="/", max_keys=1)
    assert page1["isTruncated"] is True
    assert page1["nextMarker"] == "page-2-token"
    assert seen_calls[0]["MaxKeys"] == 1
    assert "ContinuationToken" not in seen_calls[0]

    page2 = await s3_client.list_objects(
        prefix="docs/", delimiter="/", marker=page1["nextMarker"], max_keys=1
    )
    assert page2["isTruncated"] is False
    assert page2["nextMarker"] == ""
    assert seen_calls[1]["ContinuationToken"] == "page-2-token"
    assert seen_calls[1]["MaxKeys"] == 1


async def test_local_and_db_clients_support_1005_items_cursor_pagination_and_reject_bad_marker(
    tmp_path,
    monkeypatch,
):
    """非 S3 存储（Local 与 DB）支持超千项无重复无遗漏跨页，并拒绝畸形游标。"""
    # 1) Local 存储：1005 项跨默认 1000 上限分两页完整读完
    local_dir = tmp_path / "many-files"
    local_dir.mkdir()
    for idx in range(1005):
        (local_dir / f"item-{idx:04d}.txt").write_bytes(b"ok")

    local_client = LocalFileClient(
        9,
        LocalFileClientConfig(base_path=local_dir.as_posix(), domain="https://files.example.test"),
    )
    await local_client.init()

    first = await local_client.list_objects(prefix="", delimiter="/")
    assert len(first["files"]) == 1000
    assert first["isTruncated"] is True
    assert first["nextMarker"] != ""

    second = await local_client.list_objects(prefix="", delimiter="/", marker=first["nextMarker"])
    assert len(second["files"]) == 5
    assert second["isTruncated"] is False
    assert second["nextMarker"] == ""
    collected = [item["key"] for item in first["files"] + second["files"]]
    assert len(collected) == 1005 and len(set(collected)) == 1005

    with pytest.raises(ValueError, match="游标"):
        await local_client.list_objects(prefix="", delimiter="/", marker="bad-marker")

    # 2) DB 存储 + FileService.list_objects：按页查元数据且不再全前缀查表
    env = await _create_sqlite_file_stack(tmp_path, monkeypatch)
    try:
        with env.database.scope():
            cfg_id = await env.config_service.create_file_config(
                FileConfigSaveReqVO(
                    name="DB分页存储",
                    storage=FileStorageEnum.DB.code,
                    config={"domain": "https://files.example.test"},
                )
            )
            now = _utc_now()
            async with env.database.transaction() as session:
                for idx in range(105):
                    key = f"batch/file-{idx:03d}.txt"
                    session.add(
                        FileContentDO(
                            config_id=cfg_id,
                            path=key,
                            content=b"data",
                            create_time=now,
                            update_time=now,
                            deleted=False,
                        )
                    )
                    session.add(
                        FileDO(
                            config_id=cfg_id,
                            name=f"file-{idx:03d}.txt",
                            original_name=f"file-{idx:03d}.txt",
                            path=f"file-{idx:03d}.txt",
                            storage_path=key,
                            url=f"https://files.example.test/admin-api/infra/file/{cfg_id}/get/{key}",
                            visibility=FileVisibilityEnum.PUBLIC.code,
                            type="text/plain",
                            size=4,
                            create_time=now,
                            update_time=now,
                            deleted=False,
                        )
                    )

            prefix_spy = AsyncMock(side_effect=AssertionError("目录分页不应全前缀拉取所有元数据"))
            env.file_mapper.select_by_config_and_prefix = prefix_spy

            all_keys: list[str] = []
            marker: str | None = None
            pages = 0
            while True:
                pages += 1
                resp = await env.file_service.list_objects(
                    config_id=cfg_id,
                    prefix="batch/",
                    delimiter="/",
                    marker=marker,
                    max_keys=40,
                )
                all_keys.extend(obj.key for obj in resp.objects)
                if not resp.is_truncated:
                    assert resp.next_marker == ""
                    break
                assert resp.next_marker != ""
                marker = resp.next_marker
            assert pages == 3
            assert len(all_keys) == 105 and len(set(all_keys)) == 105
            prefix_spy.assert_not_awaited()

            # 非法游标经服务层映射为 400 参数异常，而不是未处理的 500 ValueError
            with pytest.raises(IllegalArgumentException):
                await env.file_service.list_objects(
                    config_id=cfg_id,
                    prefix="batch/",
                    delimiter="/",
                    marker="bad-marker",
                )
    finally:
        await env.factory.close_all_clients()
        await env.database.close()


# ---------------------------------------------------------------------------
# 4. S3 显式端点、寻址模式与区域校验（禁止按端点猜测）
# ---------------------------------------------------------------------------


def test_s3_helpers_build_domain_from_explicit_addressing_and_never_guess_region_or_endpoint():
    """无自定义域名时按显式寻址策略构造 URL，所有提供方强制显式 region 且不私自改写 endpoint。"""
    # 1) 标准 S3：即使 endpoint 带 https://，enable_path_style_access=False 也必须使用 virtual-host
    virtual_cfg = S3FileClientConfig(
        endpoint="https://s3.us-west-2.amazonaws.com",
        bucket="my-bucket",
        access_key="ak",
        access_secret="sk",
        region="us-west-2",
        enable_path_style_access=False,
    )
    assert StandardS3Helper.build_domain(virtual_cfg) == (
        "https://my-bucket.s3.us-west-2.amazonaws.com"
    )

    # 2) 标准 S3/MinIO：即使 endpoint 无协议，enable_path_style_access=True 也必须使用 path-style
    path_cfg = S3FileClientConfig(
        endpoint="minio.internal:9000",
        bucket="file-space",
        access_key="ak",
        access_secret="sk",
        region="us-east-1",
        enable_path_style_access=True,
    )
    assert StandardS3Helper.build_domain(path_cfg) == "https://minio.internal:9000/file-space"

    # 3) 阿里云 OSS / 华为云 OBS / 火山云 TOS：带 https:// 时仍必须使用与 SDK 一致的 virtual-host
    aliyun_cfg = S3FileClientConfig(
        endpoint="https://oss-cn-hangzhou.aliyuncs.com/",
        bucket="oss-bucket",
        access_key="ak",
        access_secret="sk",
        region="cn-hangzhou",
        enable_path_style_access=False,
    )
    assert AliyunOssHelper.build_domain(aliyun_cfg) == (
        "https://oss-bucket.oss-cn-hangzhou.aliyuncs.com"
    )

    huawei_cfg = S3FileClientConfig(
        endpoint="https://obs.cn-north-4.myhuaweicloud.com",
        bucket="obs-bucket",
        access_key="ak",
        access_secret="sk",
        region="cn-north-4",
        enable_path_style_access=False,
    )
    assert HuaweiObsHelper.build_domain(huawei_cfg) == (
        "https://obs-bucket.obs.cn-north-4.myhuaweicloud.com"
    )

    volcano_cfg = S3FileClientConfig(
        endpoint="https://tos-s3-cn-beijing.volces.com",
        bucket="tos-bucket",
        access_key="ak",
        access_secret="sk",
        region="cn-beijing",
        enable_path_style_access=False,
    )
    assert VolcanoTosHelper.build_domain(volcano_cfg) == (
        "https://tos-bucket.tos-s3-cn-beijing.volces.com"
    )

    # 4) 腾讯云 COS 不再私自篡改显式 endpoint（协议/主机保持原样）且不再保留废弃 region 形参
    tencent_cfg = S3FileClientConfig(
        endpoint="http://cos.ap-guangzhou.myqcloud.com",
        bucket="cos-bucket",
        access_key="ak",
        access_secret="sk",
        region="ap-guangzhou",
        enable_path_style_access=False,
    )
    assert list(inspect.signature(TencentCosHelper.build_endpoint).parameters) == ["endpoint"]
    assert TencentCosHelper.build_endpoint(tencent_cfg.endpoint) == (
        "http://cos.ap-guangzhou.myqcloud.com"
    )
    assert TencentCosHelper.build_domain(tencent_cfg) == (
        "http://cos-bucket.cos.ap-guangzhou.myqcloud.com"
    )
    tencent_client = TencentCosHelper.create_client(tencent_cfg)
    try:
        assert tencent_client.meta.endpoint_url == "http://cos.ap-guangzhou.myqcloud.com"
    finally:
        tencent_client.close()

    # 4.5) 含 "obs." 子串的自建域名不得误判为华为云 OBS，可正常启用 PathStyle 并归入标准 S3
    for self_hosted_endpoint, expected_domain in (
        ("https://blobs.internal:9000", "https://blobs.internal:9000/demo"),
        ("https://jobs.example.com", "https://jobs.example.com/demo"),
    ):
        self_hosted_cfg = S3FileClientConfig(
            endpoint=self_hosted_endpoint,
            bucket="demo",
            access_key="ak",
            access_secret="sk",
            region="us-east-1",
            enable_path_style_access=True,
        )
        assert S3ServiceFactory.detect_service_type(self_hosted_cfg) == "standard"
        assert S3ServiceFactory.build_domain(self_hosted_cfg) == expected_domain

    # 5) 华为云 OBS 不再从 endpoint 猜测 region，缺 region 立即报 ValueError
    fake_obs = SimpleNamespace(
        endpoint="obs.cn-north-4.myhuaweicloud.com",
        bucket="obs-bucket",
        access_key="ak",
        access_secret="sk",
        region="",
        domain=None,
        enable_path_style_access=False,
    )
    with pytest.raises(ValueError, match="region"):
        HuaweiObsHelper.create_client(fake_obs)
    assert not hasattr(HuaweiObsHelper, "extract_region_from_endpoint")

    # 6) 仅支持虚拟主机的四家云厂商启用 PathStyle 时，在配置校验处直接拒绝
    for provider_endpoint in (
        "oss-cn-hangzhou.aliyuncs.com",
        "cos.ap-shanghai.myqcloud.com",
        "obs.cn-north-4.myhuaweicloud.com",
        "tos-s3-cn-beijing.volces.com",
    ):
        with pytest.raises(ValidationError, match="PathStyle"):
            S3FileClientConfig(
                endpoint=provider_endpoint,
                bucket="demo",
                access_key="ak",
                access_secret="sk",
                region="cn-north-1",
                enable_path_style_access=True,
            )

    # 7) endpoint 带非空路径段直接拒绝
    with pytest.raises(ValidationError) as raised:
        S3FileClientConfig(
            endpoint="https://s3.us-east-1.amazonaws.com/extra/path",
            bucket="demo",
            access_key="ak",
            access_secret="sk",
            region="us-east-1",
        )
    assert raised.value.errors()[0]["type"] == "validation.infra.file.endpoint_path"


# ---------------------------------------------------------------------------
# 5. 改名按对象路径重建 URL（重复路径段与错位前缀拦截）
# ---------------------------------------------------------------------------


def test_renamed_file_url_handles_repeated_segments_and_rejects_extra_path_prefix():
    """改名按对象路径重建地址，不破坏路由段与重复路径段，同时拒绝路径错位的坏登记。"""
    repeated_row = FileDO(
        id=1,
        config_id=7,
        name="file",
        original_name="file",
        path="file",
        storage_path="file/file/file",
        url="https://files.example.test/admin-api/infra/file/7/get/file/file/file",
        visibility=FileVisibilityEnum.PUBLIC.code,
        type="text/plain",
        size=1,
    )
    assert (
        FileServiceImpl._renamed_file_url(
            repeated_row,
            "file/file/photo",
            expected_public_prefix="https://files.example.test/admin-api/infra/file/7/get/",
        )
        == "https://files.example.test/admin-api/infra/file/7/get/file/file/photo"
    )

    # URL 中多出未登记的 /other/ 路径段但末尾巧合匹配 /a.png 时，必须报 CONFLICT
    spoofed_prefix_row = FileDO(
        id=2,
        config_id=7,
        name="a.png",
        original_name="a.png",
        path="a.png",
        storage_path="a.png",
        url="https://files.example.test/admin-api/infra/file/7/get/other/a.png",
        visibility=FileVisibilityEnum.PUBLIC.code,
        type="image/png",
        size=1,
    )
    with pytest.raises(ServiceException) as conflict_err:
        FileServiceImpl._renamed_file_url(
            spoofed_prefix_row,
            "b.png",
            expected_public_prefix="https://files.example.test/admin-api/infra/file/7/get/",
        )
    assert conflict_err.value.error_code is GlobalErrorCodeConstants.CONFLICT

    # 必填 expected_public_prefix，不再提供缺失回退分支
    with pytest.raises(TypeError):
        FileServiceImpl._renamed_file_url(repeated_row, "file/file/photo")

    # 代理路径前夹带多余段、跨域名或 S3 配置下混入代理后缀均不得绕过 expected_public_prefix
    bypass_cases = [
        (
            "https://evil.other.test/extra/admin-api/infra/file/7/get/a.png",
            "https://files.example.test/admin-api/infra/file/7/get/",
        ),
        (
            "https://evil.other.test/extra/admin-api/infra/file/7/get/a.png",
            "https://mybucket.s3.us-east-1.amazonaws.com/",
        ),
        (
            "https://other.example.test/admin-api/infra/file/7/get/a.png",
            "https://files.example.test/admin-api/infra/file/7/get/",
        ),
    ]
    for bad_url, expected_prefix in bypass_cases:
        bad_row = FileDO(
            id=3,
            config_id=7,
            name="a.png",
            original_name="a.png",
            path="a.png",
            storage_path="a.png",
            url=bad_url,
            visibility=FileVisibilityEnum.PUBLIC.code,
            type="image/png",
            size=1,
        )
        with pytest.raises(ServiceException) as bypass_err:
            FileServiceImpl._renamed_file_url(
                bad_row,
                "b.png",
                expected_public_prefix=expected_prefix,
            )
        assert bypass_err.value.error_code is GlobalErrorCodeConstants.CONFLICT


# ---------------------------------------------------------------------------
# 6. 首次上传锁定配置版本（在途切换存储根/域名/删除配置时拒登记并清旧根）
# ---------------------------------------------------------------------------


async def test_first_upload_rejects_registration_and_cleans_old_root_when_config_moves_in_flight(
    tmp_path,
    monkeypatch,
):
    """首次上传在途并发切换本地根或公开域名时，登记事务锁行检出冲突并清理旧根物理对象。"""
    env = await _create_sqlite_file_stack(tmp_path, monkeypatch)
    root_a = env.allowed_root / "root-a"
    root_b = env.allowed_root / "root-b"
    root_a.mkdir()
    root_b.mkdir()
    try:
        with env.database.scope():
            cfg_id = await env.config_service.create_file_config(
                FileConfigSaveReqVO(
                    name="首次上传竞态存储",
                    storage=FileStorageEnum.LOCAL.code,
                    config={
                        "basePath": root_a.as_posix(),
                        "domain": "https://old-domain.example.test",
                    },
                )
            )
            client_a = await env.config_service.get_file_client(cfg_id)
            assert isinstance(client_a, LocalFileClient)

            upload_written = asyncio.Event()
            proceed_registration = asyncio.Event()
            original_upload = client_a.upload

            async def _paused_upload(path, content, file_type=None):
                result = await original_upload(path, content, file_type)
                upload_written.set()
                await asyncio.wait_for(proceed_registration.wait(), timeout=5.0)
                return result

            client_a.upload = _paused_upload

            upload_task = asyncio.create_task(
                env.file_service.create_file(
                    content=PNG_BYTES,
                    visibility=FileVisibilityEnum.PUBLIC,
                    name="first.png",
                    path="first.png",
                    config_id=cfg_id,
                )
            )

            # 等待物理写入旧根 A 完成，但尚未进入登记事务
            await asyncio.wait_for(upload_written.wait(), timeout=5.0)
            assert (root_a / "first.png").is_file()

            # 此时并发更新配置：尚无登记文件，允许切换存储根到 B
            await env.config_service.update_file_config(
                FileConfigSaveReqVO(
                    id=str(cfg_id),
                    name="首次上传竞态存储",
                    storage=FileStorageEnum.LOCAL.code,
                    config={
                        "basePath": root_b.as_posix(),
                        "domain": "https://old-domain.example.test",
                    },
                )
            )

            # 放行原上传进入登记事务：必须发现配置位置已变更，抛 CONFLICT 并清理旧根 A
            proceed_registration.set()
            with pytest.raises(ServiceException) as caught:
                await asyncio.wait_for(upload_task, timeout=5.0)
            assert caught.value.error_code is GlobalErrorCodeConstants.CONFLICT

            assert not (root_a / "first.png").exists(), "旧根残留未清理的物理对象"
            assert not (root_b / "first.png").exists()
            assert await env.file_mapper.select_count_by_config_id(cfg_id) == 0

            # 进一步验证公开文件在途仅变更 domain 时同样冲突并清理旧物理对象
            client_b = await env.config_service.get_file_client(cfg_id)
            upload_written_2 = asyncio.Event()
            proceed_reg_2 = asyncio.Event()
            orig_upload_b = client_b.upload

            async def _paused_upload_b(path, content, file_type=None):
                res = await orig_upload_b(path, content, file_type)
                upload_written_2.set()
                await asyncio.wait_for(proceed_reg_2.wait(), timeout=5.0)
                return res

            client_b.upload = _paused_upload_b
            task2 = asyncio.create_task(
                env.file_service.create_file(
                    content=PNG_BYTES,
                    visibility=FileVisibilityEnum.PUBLIC,
                    name="domain-race.png",
                    path="domain-race.png",
                    config_id=cfg_id,
                )
            )
            await asyncio.wait_for(upload_written_2.wait(), timeout=5.0)
            assert (root_b / "domain-race.png").is_file()

            await env.config_service.update_file_config(
                FileConfigSaveReqVO(
                    id=str(cfg_id),
                    name="首次上传竞态存储",
                    storage=FileStorageEnum.LOCAL.code,
                    config={
                        "basePath": root_b.as_posix(),
                        "domain": "https://new-domain.example.test",
                    },
                )
            )
            proceed_reg_2.set()
            with pytest.raises(ServiceException) as domain_race_err:
                await asyncio.wait_for(task2, timeout=5.0)
            assert domain_race_err.value.error_code is GlobalErrorCodeConstants.CONFLICT
            assert not (root_b / "domain-race.png").exists()
            assert await env.file_mapper.select_count_by_config_id(cfg_id) == 0
    finally:
        await env.factory.close_all_clients()
        await env.database.close()


async def test_s3_first_upload_with_factory_evict_defers_close_and_cleans_old_bucket_for_move_domain_and_delete(
    tmp_path,
    monkeypatch,
):
    """S3 首次上传在途并发换桶、换域或删配置时，工厂延迟关闭旧客户端直至清理完成，不留孤儿对象且无 AttributeError。"""
    env = await _create_sqlite_file_stack(tmp_path, monkeypatch)
    buckets: dict[str, dict[str, bytes]] = {"bucket-a": {}, "bucket-b": {}}
    created_sync_clients: list[object] = []

    class _FakeSyncS3Client:
        def __init__(self, bucket: str) -> None:
            self.bucket = bucket
            self.closed = False

        def put_object(self, *, Bucket: str, Key: str, Body: bytes, **_kwargs):
            if self.closed:
                raise RuntimeError("closed client")
            assert _kwargs["IfNoneMatch"] == "*"
            buckets[Bucket][Key] = Body
            return {"VersionId": f"version-{Key}"}

        def delete_object(self, *, Bucket: str, Key: str, VersionId: str):
            assert VersionId == f"version-{Key}"
            if self.closed:
                raise RuntimeError("closed client")
            buckets.setdefault(Bucket, {}).pop(Key, None)
            return {}

        def close(self) -> None:
            self.closed = True

    def _fake_create_client(config: S3FileClientConfig):
        client = _FakeSyncS3Client(config.bucket)
        created_sync_clients.append(client)
        return client

    monkeypatch.setattr(S3ServiceFactory, "create_client", _fake_create_client)

    warnings: list[str] = []
    sink_id = logger.add(lambda msg: warnings.append(str(msg)), level="WARNING")
    try:
        with env.database.scope():
            cfg_id = await env.config_service.create_file_config(
                FileConfigSaveReqVO(
                    name="S3 首次上传竞态",
                    storage=FileStorageEnum.S3.code,
                    config={
                        "endpoint": "https://minio.internal:9000",
                        "bucket": "bucket-a",
                        "accessKey": "ak",
                        "accessSecret": "sk",
                        "region": "us-east-1",
                        "domain": "https://old-s3.example.test",
                        "enablePathStyleAccess": True,
                    },
                )
            )

            async def _run_race(filename: str, expected_bucket: str, concurrent_mutation):
                upload_written = asyncio.Event()
                proceed_reg = asyncio.Event()
                original_upload = S3FileClient.upload

                async def _paused_upload(self, path, content, file_type=None):
                    url = await original_upload(self, path, content, file_type)
                    if self.get_id() == cfg_id:
                        upload_written.set()
                        await asyncio.wait_for(proceed_reg.wait(), timeout=5.0)
                    return url

                with monkeypatch.context() as mp:
                    mp.setattr(S3FileClient, "upload", _paused_upload)
                    upload_task = asyncio.create_task(
                        env.file_service.create_file(
                            content=PNG_BYTES,
                            visibility=FileVisibilityEnum.PUBLIC,
                            name=filename,
                            path=filename,
                            config_id=cfg_id,
                        )
                    )
                    try:
                        await asyncio.wait_for(upload_written.wait(), timeout=5.0)
                        in_flight_client = env.factory.clients[cfg_id]
                        assert isinstance(in_flight_client, S3FileClient)
                        in_flight_sync = in_flight_client.sync_client
                        assert in_flight_sync is not None
                        assert filename in buckets[expected_bucket]

                        await concurrent_mutation()

                        # 并发更新/删除已触发 factory.evict，但在途上传未释放前不得关闭旧客户端
                        assert in_flight_client.sync_client is in_flight_sync
                        assert in_flight_sync.closed is False

                        proceed_reg.set()
                        with pytest.raises(ServiceException) as caught:
                            await asyncio.wait_for(upload_task, timeout=5.0)
                        assert caught.value.error_code is GlobalErrorCodeConstants.CONFLICT
                    finally:
                        if not upload_task.done():
                            proceed_reg.set()
                            upload_task.cancel()
                            try:
                                await asyncio.wait_for(upload_task, timeout=5.0)
                            except (asyncio.CancelledError, TimeoutError):
                                pass

                # 上传及旧桶清理完成后，孤儿对象必须被删除且旧客户端已延迟关闭
                assert buckets["bucket-a"] == {}
                assert buckets["bucket-b"] == {}
                assert in_flight_client.sync_client is None
                assert in_flight_sync.closed is True
                assert await env.file_mapper.select_count_by_config_id(cfg_id) == 0

            # 1) 并发换桶
            await _run_race(
                "move-bucket.png",
                "bucket-a",
                lambda: env.config_service.update_file_config(
                    FileConfigSaveReqVO(
                        id=str(cfg_id),
                        name="S3 首次上传竞态",
                        storage=FileStorageEnum.S3.code,
                        config={
                            "endpoint": "https://minio.internal:9000",
                            "bucket": "bucket-b",
                            "accessKey": "ak",
                            "accessSecret": "sk",
                            "region": "us-east-1",
                            "domain": "https://old-s3.example.test",
                            "enablePathStyleAccess": True,
                        },
                    )
                ),
            )

            # 2) 并发换公开域名
            await _run_race(
                "move-domain.png",
                "bucket-b",
                lambda: env.config_service.update_file_config(
                    FileConfigSaveReqVO(
                        id=str(cfg_id),
                        name="S3 首次上传竞态",
                        storage=FileStorageEnum.S3.code,
                        config={
                            "endpoint": "https://minio.internal:9000",
                            "bucket": "bucket-b",
                            "accessKey": "ak",
                            "accessSecret": "sk",
                            "region": "us-east-1",
                            "domain": "https://new-s3.example.test",
                            "enablePathStyleAccess": True,
                        },
                    )
                ),
            )

            # 3) 并发删除配置
            await _run_race(
                "delete-config.png",
                "bucket-b",
                lambda: env.config_service.delete_file_config(cfg_id),
            )

            assert not any("文件入库失败后清理存储对象失败" in entry for entry in warnings), (
                warnings
            )
            assert not any("AttributeError" in entry for entry in warnings), warnings
            assert len(created_sync_clients) == 3
    finally:
        logger.remove(sink_id)
        await env.factory.close_all_clients()
        await env.database.close()


async def test_delete_file_config_batch_locks_all_ids_sorted_before_checking_counts():
    """批量删除存储配置先按升序一次锁定全部配置行，再逐一检查文件引用与执行删除。"""
    events: list[tuple[str, object]] = []
    rows = [
        FileConfigDO(id=2, name="c2", storage=1, master=False, status=1, config={}),
        FileConfigDO(id=5, name="c5", storage=1, master=False, status=1, config={}),
    ]

    async def _lock_ids(config_ids):
        events.append(("lock", list(config_ids)))
        return rows

    async def _count_files(config_id):
        events.append(("count", config_id))
        return 0

    async def _delete_row(config_id):
        events.append(("delete", config_id))
        return 1

    service = FileConfigServiceImpl()
    service.mapper = SimpleNamespace(
        select_by_ids_for_update=AsyncMock(side_effect=_lock_ids),
        delete_by_id=AsyncMock(side_effect=_delete_row),
    )
    service.files = SimpleNamespace(select_count_by_config_id=AsyncMock(side_effect=_count_files))
    service.factory = SimpleNamespace(evict=AsyncMock())
    service.database = SimpleNamespace(after_commit=lambda cb, name="": None)

    deleted = await FileConfigServiceImpl.delete_file_config_batch.__wrapped__(service, [5, 2, 5])
    assert deleted == 2
    assert events == [
        ("lock", [2, 5]),
        ("count", 2),
        ("count", 5),
        ("delete", 2),
        ("delete", 5),
    ]
