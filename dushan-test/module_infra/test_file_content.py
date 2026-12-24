from contextlib import asynccontextmanager
from datetime import UTC, datetime
from types import SimpleNamespace
from unittest.mock import AsyncMock

import pytest
from sqlalchemy import create_engine
from sqlalchemy.orm import Session

from framework.common.exception import ServiceException
from module_infra.api.file.file_api_impl import FileApiImpl
from module_infra.dal.dataobject.file.file_config_do import FileConfigDO
from module_infra.dal.dataobject.file.file_do import FileDO
from module_infra.dal.mapper.file.file_mapper import FileMapper
from module_infra.definitions.constants.error_code_constants import ErrorCodeConstants
from module_infra.definitions.enums.file.file_visibility_enum import FileVisibilityEnum
from module_infra.service.file.bo.file_content_bo import FileContentBO
from module_infra.service.file.file_service_impl import FileServiceImpl

pytestmark = pytest.mark.unit


@pytest.fixture
def file_service():
    row = FileDO(
        config_id=7,
        storage_path="docs/report.txt",
        name="报告.txt",
        type="image/png",
        visibility=FileVisibilityEnum.PUBLIC.code,
    )
    mapper = SimpleNamespace(select_by_storage_path=AsyncMock(return_value=row))
    storage = SimpleNamespace(get_content=AsyncMock(return_value=b"content"))
    client_getter = AsyncMock(return_value=storage)

    @asynccontextmanager
    async def _lease_file_client(config_id: int):
        yield await client_getter(config_id)

    configs = SimpleNamespace(
        get_file_client=client_getter,
        lease_file_client=_lease_file_client,
    )
    service = FileServiceImpl()
    service.file_mapper, service.file_config_service = mapper, configs
    return service, mapper, storage, configs


@pytest.mark.parametrize(
    "visibility,public_only",
    [
        (FileVisibilityEnum.PUBLIC, True),
        (FileVisibilityEnum.PUBLIC, False),
        (FileVisibilityEnum.PRIVATE, False),
    ],
)
async def test_find_file_returns_database_name_and_mime(file_service, visibility, public_only):
    service, mapper, storage, configs = file_service
    mapper.select_by_storage_path.return_value.visibility = visibility.code
    mapper.select_by_storage_path.return_value.storage_path = "docs/report_123456.txt"

    file = await service.find_file(7, "docs/report_123456.txt", public_only=public_only)

    assert file == FileContentBO(name="报告.txt", type="image/png", content=b"content")
    mapper.select_by_storage_path.assert_awaited_once_with(7, "docs/report_123456.txt")
    configs.get_file_client.assert_awaited_once_with(7)
    storage.get_content.assert_awaited_once_with("docs/report_123456.txt")


@pytest.mark.parametrize("unavailable", ["missing_record", "private_record", "missing_object"])
async def test_find_file_returns_none_for_unavailable_files(file_service, unavailable):
    service, mapper, storage, configs = file_service
    if unavailable == "missing_record":
        mapper.select_by_storage_path.return_value = None
    elif unavailable == "private_record":
        mapper.select_by_storage_path.return_value.visibility = FileVisibilityEnum.PRIVATE.code
    else:
        storage.get_content.side_effect = FileNotFoundError("docs/report.txt")

    assert await service.find_file(7, "docs/report.txt", public_only=True) is None

    if unavailable == "missing_object":
        storage.get_content.assert_awaited_once_with("docs/report.txt")
    else:
        configs.get_file_client.assert_not_awaited()
        storage.get_content.assert_not_awaited()


async def test_find_file_does_not_hide_storage_failures(file_service):
    service, _, storage, _ = file_service
    storage.get_content.side_effect = PermissionError("access denied")
    with pytest.raises(PermissionError, match="access denied"):
        await service.find_file(7, "docs/report.txt", public_only=False)


async def test_find_file_preserves_missing_configuration_error(file_service):
    service, _, storage, configs = file_service
    configs.get_file_client.return_value = None
    with pytest.raises(ServiceException) as caught:
        await service.find_file(7, "docs/report.txt", public_only=False)
    assert caught.value.error_code is ErrorCodeConstants.FILE_CONFIG_DATA_NOT_EXISTS
    storage.get_content.assert_not_awaited()


@pytest.fixture
def file_api():
    service = SimpleNamespace(
        find_file=AsyncMock(
            return_value=FileContentBO(name="报告.txt", type="text/plain", content=b"content")
        )
    )
    api = FileApiImpl()
    api.file_service = service
    return api, service


async def test_file_api_get_content_preserves_bytes_and_missing_error(file_api):
    api, service = file_api
    assert await api.get_file_content(7, "docs/report.txt") == b"content"
    service.find_file.assert_awaited_once_with(7, "docs/report.txt", public_only=False)

    service.find_file.return_value = None
    with pytest.raises(FileNotFoundError, match="docs/report.txt"):
        await api.get_file_content(7, "docs/report.txt")


async def test_file_api_get_content_rejects_empty_path(file_api):
    api, service = file_api
    with pytest.raises(ValueError, match="文件路径不能为空"):
        await api.get_file_content(7, "")
    service.find_file.assert_not_awaited()


@pytest.mark.parametrize(
    "mime_type,visibility,expected",
    [
        ("image/png", FileVisibilityEnum.PUBLIC.code, True),
        ("image/jpeg", FileVisibilityEnum.PUBLIC.code, True),
        ("image/gif", FileVisibilityEnum.PUBLIC.code, True),
        ("image/webp", FileVisibilityEnum.PUBLIC.code, True),
        ("image/bmp", FileVisibilityEnum.PUBLIC.code, False),
        ("image/svg+xml", FileVisibilityEnum.PUBLIC.code, False),
        ("text/plain", FileVisibilityEnum.PUBLIC.code, False),
        ("image/png", FileVisibilityEnum.PRIVATE.code, False),
    ],
)
async def test_file_service_is_public_image_url_checks_visibility_and_avatar_mime(
    mime_type, visibility, expected
):
    url = "https://files.example.test/admin-api/infra/file/7/get/usage/avatar/a.png"
    row = FileDO(url=url, visibility=visibility, type=mime_type, size=10)
    mapper = SimpleNamespace(select_list_by_url=AsyncMock(return_value=[row]))
    service = FileServiceImpl()
    service.file_mapper = mapper

    assert await service.is_public_image_url(url) is expected
    mapper.select_list_by_url.assert_awaited_once_with(url)


async def test_file_service_is_public_image_url_requires_exact_url_and_handles_empty_or_missing():
    url = "https://files.example.test/admin-api/infra/file/7/get/usage/avatar/Case.png"
    mapper = SimpleNamespace(select_list_by_url=AsyncMock(return_value=[]))
    service = FileServiceImpl()
    service.file_mapper = mapper

    assert await service.is_public_image_url("") is False
    mapper.select_list_by_url.assert_awaited_once_with("")
    mapper.select_list_by_url.reset_mock()

    assert await service.is_public_image_url(url) is False
    mapper.select_list_by_url.assert_awaited_once_with(url)

    # 数据库排序规则大小写不敏感时，仍要求与提交值逐字符完全一致
    mapper.select_list_by_url.reset_mock()
    mapper.select_list_by_url.return_value = [
        FileDO(
            url=url.lower(),
            visibility=FileVisibilityEnum.PUBLIC.code,
            type="image/png",
            size=10,
        )
    ]
    assert await service.is_public_image_url(url) is False

    # 超出 2 MiB 或大小为 0 的公开图片均不得通过公开图片准入
    for invalid_size in (0, 2 * 1024 * 1024 + 1):
        mapper.select_list_by_url.return_value = [
            FileDO(
                url=url,
                visibility=FileVisibilityEnum.PUBLIC.code,
                type="image/png",
                size=invalid_size,
            )
        ]
        assert await service.is_public_image_url(url) is False


async def test_file_api_is_public_image_url_checks_registered_public_images():
    service = SimpleNamespace(is_public_image_url=AsyncMock(return_value=True))
    api = FileApiImpl()
    api.file_service = service

    target_url = "https://files.example.test/admin-api/infra/file/7/get/usage/avatar/ok.png"
    assert await api.is_public_image_url(target_url) is True
    service.is_public_image_url.assert_awaited_once_with(target_url)

    # SQLite 实查登记记录，保留同一地址下不同可见性的样本。
    engine = create_engine("sqlite://")
    FileConfigDO.__table__.create(engine)
    FileDO.__table__.create(engine)
    audit = dict(
        create_time=datetime.now(UTC).replace(tzinfo=None),
        update_time=datetime.now(UTC).replace(tzinfo=None),
    )

    public_url = "https://files.example.test/admin-api/infra/file/7/get/usage/avatar/public.png"
    private_url = "/admin-api/infra/file/private/7/usage/avatar/private.png"
    text_url = "https://files.example.test/admin-api/infra/file/7/get/docs/readme.txt"
    dup_url = "https://files.example.test/admin-api/infra/file/7/get/usage/avatar/dup.webp"

    with Session(engine) as session:
        session.add_all(
            [
                FileConfigDO(id=7, name="files", storage=1, config={}, **audit),
                FileDO(
                    id=1,
                    config_id=7,
                    name="public.png",
                    original_name="public.png",
                    path="public.png",
                    storage_path="usage/avatar/public.png",
                    url=public_url,
                    visibility=FileVisibilityEnum.PUBLIC.code,
                    type="image/png",
                    size=10,
                    **audit,
                ),
                FileDO(
                    id=2,
                    config_id=7,
                    name="private.png",
                    original_name="private.png",
                    path="private.png",
                    storage_path="usage/avatar/private.png",
                    url=private_url,
                    visibility=FileVisibilityEnum.PRIVATE.code,
                    type="image/png",
                    size=10,
                    **audit,
                ),
                FileDO(
                    id=3,
                    config_id=7,
                    name="readme.txt",
                    original_name="readme.txt",
                    path="readme.txt",
                    storage_path="docs/readme.txt",
                    url=text_url,
                    visibility=FileVisibilityEnum.PUBLIC.code,
                    type="text/plain",
                    size=10,
                    **audit,
                ),
                FileDO(
                    id=4,
                    config_id=7,
                    name="dup.webp",
                    original_name="dup.webp",
                    path="dup.webp",
                    storage_path="usage/avatar/dup-1.webp",
                    url=dup_url,
                    visibility=FileVisibilityEnum.PRIVATE.code,
                    type="image/webp",
                    size=10,
                    **audit,
                ),
                FileDO(
                    id=5,
                    config_id=7,
                    name="dup.webp",
                    original_name="dup.webp",
                    path="dup.webp",
                    storage_path="usage/avatar/dup-2.webp",
                    url=dup_url,
                    visibility=FileVisibilityEnum.PUBLIC.code,
                    type="image/webp",
                    size=10,
                    **audit,
                ),
            ]
        )
        session.commit()

    real_mapper = FileMapper()
    real_service = FileServiceImpl()
    real_service.file_mapper = real_mapper
    real_api = FileApiImpl()
    real_api.file_service = real_service

    try:
        with Session(engine) as session:
            real_mapper.read = AsyncMock(side_effect=session.execute)
            assert await real_api.is_public_image_url(public_url) is True
            assert await real_api.is_public_image_url(dup_url) is True
            assert await real_api.is_public_image_url("") is False
            assert await real_api.is_public_image_url(private_url) is False
            assert await real_api.is_public_image_url(text_url) is False
            assert await real_api.is_public_image_url("https://external.example/a.png") is False
    finally:
        engine.dispose()
