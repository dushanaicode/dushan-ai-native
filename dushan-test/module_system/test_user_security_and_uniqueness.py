from __future__ import annotations

import asyncio
import importlib.util
import io
import os
import re
from collections import Counter
from datetime import datetime
from functools import lru_cache
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import AsyncMock, Mock
from uuid import uuid4

import pytest
import pytest_asyncio
import yaml
from fastapi import FastAPI
from fastapi.exceptions import RequestValidationError
from httpx import ASGITransport, AsyncClient
from openpyxl import Workbook
from pydantic import SecretStr, ValidationError
from sqlalchemy import select
from sqlalchemy.exc import NoResultFound
from sqlalchemy.ext.asyncio import async_sessionmaker, create_async_engine

from fixtures.config_factory import ConfigFactory
from fixtures.resource_ownership import load_multidb_targets, owned_redis_database
from framework.common.enums import StatusEnum
from framework.common.exception import (
    IllegalArgumentException,
    ServiceException,
)
from framework.common.page import PageResult
from framework.starter_database.connection.engine_entry import EngineEntry
from framework.starter_database.ddl.ddl_cli import DdlCli
from framework.starter_database.public import (
    BaseDO,
    DatabaseSettings,
    DataSourceSettings,
    SessionProvider,
)
from framework.starter_excel.config.excel_settings import ExcelSettings
from framework.starter_excel.public import ExcelReader
from framework.starter_web.exception.global_exception_handler import GlobalExceptionHandler
from framework.starter_web.public import Result
from module_system.controller.admin.auth.vo.auth.auth_register_req_vo import AuthRegisterReqVO
from module_system.controller.admin.oauth2.oauth2_user_controller import Oauth2UserController
from module_system.controller.admin.oauth2.vo.user.oauth2_user_update_req_vo import (
    OAuth2UserUpdateReqVO,
)
from module_system.controller.admin.user.user_profile_controller import UserProfileController
from module_system.controller.admin.user.vo.profile.user_profile_update_req_vo import (
    UserProfileUpdateReqVO,
)
from module_system.controller.admin.user.vo.user.user_create_req_vo import UserCreateReqVO
from module_system.controller.admin.user.vo.user.user_import_excel_vo import UserImportExcelVO
from module_system.controller.admin.user.vo.user.user_page_req_vo import UserPageReqVO
from module_system.controller.admin.user.vo.user.user_update_req_vo import UserUpdateReqVO
from module_system.dal.dataobject.dept.dept_do import DeptDO
from module_system.dal.dataobject.user.admin_user_do import AdminUserDO
from module_system.dal.mapper.auth.system_authentication_mapper import SystemAuthenticationMapper
from module_system.dal.mapper.user.admin_user_mapper import AdminUserMapper
from module_system.definitions.constants.error_code_constants import ErrorCodeConstants
from module_system.definitions.enums.common.common_sex_enum import CommonSexEnum
from module_system.service.user.admin_user_service_impl import AdminUserServiceImpl
from server.starter_server import StarterServer

DdlCli._import_models("module_system")
DdlCli._import_models("module_infra")


@lru_cache(maxsize=1)
def _load_multidb_business_cls():
    path = Path(__file__).resolve().parents[1] / "server" / "test_multidb_business.py"
    spec = importlib.util.spec_from_file_location("_dushan_user_multidb_fixture", path)
    if spec is None or spec.loader is None:
        raise RuntimeError(f"无法加载多数据库共享夹具模块：{path}")
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module.TestMultidbBusiness


def _make_import_xlsx(rows: list[list[object]]) -> bytes:
    workbook = Workbook()
    sheet = workbook.active
    sheet.append(["用户账号", "用户昵称", "部门编号", "用户邮箱", "手机号码", "性别", "状态"])
    for row in rows:
        sheet.append(row)
    buffer = io.BytesIO()
    workbook.save(buffer)
    return buffer.getvalue()


@pytest.mark.unit
async def test_import_workbook_helper_matches_user_import_excel_vo():
    """测试构造的用户导入工作簿须满足实际 ExcelReader 严格表头与枚举转换契约。"""
    xlsx_bytes = _make_import_xlsx([["Alice", "爱丽丝", "100", None, None, "男", "关闭"]])
    reader = ExcelReader(
        ExcelSettings(
            header_font_bold=True,
            header_font_size=11,
            auto_adjust_column_width=True,
            min_column_width=10,
            max_column_width=50,
            max_import_rows=1000,
            max_concurrent_imports=4,
            max_export_rows=1000,
            max_columns=50,
            max_cells=50000,
            max_upload_size_bytes=5 * 1024 * 1024,
            max_archive_entries=100,
            max_uncompressed_size_bytes=20 * 1024 * 1024,
            max_cell_text_length=2000,
            max_errors=20,
            max_dropdown_options=500,
            template_rows=100,
            money_decimal_places=2,
            formula_policy="reject",
            unknown_columns="reject",
        )
    )
    upload = SimpleNamespace(
        filename="disable.xlsx",
        content_type="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
        file=io.BytesIO(xlsx_bytes),
    )
    rows = await reader.read(upload, UserImportExcelVO)
    assert len(rows) == 1
    assert rows[0].username == "Alice"
    assert rows[0].nickname == "爱丽丝"
    assert rows[0].dept_id == 100
    assert rows[0].email is None
    assert rows[0].mobile is None
    assert rows[0].sex == CommonSexEnum.MALE.code
    assert rows[0].status == StatusEnum.DISABLE.code


@pytest.mark.unit
@pytest.mark.parametrize(
    "payload",
    [
        {"email": "changed@example.com"},
        {"email": None},
        {"mobile": "13800138999"},
        {"mobile": None},
        {"nickname": "合法昵称", "mobile": "13800138999"},
        {"nickname": "合法昵称", "email": "changed@example.com"},
    ],
)
def test_profile_update_vo_rejects_recovery_channels(payload):
    """普通个人资料更新模型拒绝提交邮箱或手机号，防止绕过验证改绑。"""
    with pytest.raises(ValidationError):
        UserProfileUpdateReqVO.model_validate(payload)


@pytest.mark.unit
@pytest.mark.parametrize(
    ("payload", "expected_field"),
    [
        ({"email": "changed@example.com"}, "email"),
        ({"mobile": "13800138999"}, "mobile"),
    ],
)
async def test_profile_update_http_validation_returns_422_with_rejected_field_names(
    payload, expected_field
):
    """经由 FastAPI 请求校验层提交多余的邮箱或手机号字段时，统一返回 422 与字段名。"""
    app = FastAPI()
    handler = GlobalExceptionHandler(debug=False)
    app.add_exception_handler(RequestValidationError, handler.handle_validation_exception)

    @app.put("/admin-api/system/user/profile/update")
    async def _update_profile(req_vo: UserProfileUpdateReqVO):
        return Result.success(data=req_vo.nickname)

    async with AsyncClient(
        transport=ASGITransport(app=app), base_url="http://testserver"
    ) as client:
        response = (await client.put("/admin-api/system/user/profile/update", json=payload)).json()
    assert response["code"] == 422, response
    fields = response["error"]["fields"]
    assert [item["field"] for item in fields] == [expected_field], response


@pytest.mark.unit
@pytest.mark.parametrize(
    "payload",
    [
        {"nickname": "OAuth 昵称", "email": "hijack@example.com"},
        {"nickname": "OAuth 昵称", "mobile": "13900139999"},
        {"nickname": "OAuth 昵称", "email": None},
        {"nickname": "OAuth 昵称", "mobile": None},
    ],
)
async def test_oauth2_profile_update_cannot_write_recovery_channels(payload):
    """经由 OAuth2 资料入口提交邮箱或手机号时，转换到普通资料模型即被拒绝。"""
    user_service = SimpleNamespace(update_user_profile=AsyncMock())
    security = SimpleNamespace(require=Mock(return_value=SimpleNamespace(account_id="1024")))

    with pytest.raises(ValidationError):
        await Oauth2UserController.update_user_info(
            OAuth2UserUpdateReqVO(**payload), user_service, security
        )
    user_service.update_user_profile.assert_not_awaited()


@pytest.mark.unit
async def test_update_user_profile_service_whitelist_excludes_contacts():
    """即使用自定义对象绕过请求模型直调服务，普通资料写入也不得更新邮箱或手机。"""
    service = AdminUserServiceImpl()
    service.access_policy = SimpleNamespace(protect_owner_account=Mock())
    service.revisions = SimpleNamespace(advance=AsyncMock())
    service._validate_user_exists = AsyncMock()
    service.user_mapper = SimpleNamespace(update_by_id=AsyncMock())
    forged = SimpleNamespace(
        model_fields_set={"nickname", "email", "mobile"},
        nickname="安全昵称",
        email="hijack@example.com",
        mobile="13900139999",
        avatar=None,
        to_write_dict=lambda *, fields: {
            key: value
            for key, value in {
                "nickname": "安全昵称",
                "email": "hijack@example.com",
                "mobile": "13900139999",
            }.items()
            if key in fields
        },
    )

    from inspect import unwrap

    await unwrap(AdminUserServiceImpl.update_user_profile)(service, 1024, forged)

    entity = service.user_mapper.update_by_id.await_args.args[0]
    written = {k: v for k, v in vars(entity).items() if k != "_sa_instance_state"}
    assert written == {"id": 1024, "nickname": "安全昵称"}


@pytest.mark.unit
async def test_bind_verified_mobile_checks_global_uniqueness_and_owner_protection():
    """受控改绑手机号通过全局主库判重并拒绝不可用号码，且保护唯一所有者账号。"""
    from inspect import unwrap

    service = AdminUserServiceImpl()
    service.access_policy = SimpleNamespace(protect_owner_account=Mock())
    service.revisions = SimpleNamespace(advance=AsyncMock())
    service._validate_user_exists = AsyncMock(return_value=AdminUserDO(id=1024, username="alice"))
    service.authentication = SimpleNamespace(mobile_taken=AsyncMock(return_value=True))
    service.user_mapper = SimpleNamespace(update_by_id=AsyncMock())

    with pytest.raises(ServiceException) as conflict:
        await unwrap(AdminUserServiceImpl.bind_verified_mobile)(service, 1024, "13800138000")
    assert conflict.value.error_code == ErrorCodeConstants.USER_MOBILE_EXISTS
    service.authentication.mobile_taken.assert_awaited_once_with(
        "13800138000", exclude_user_id=1024
    )
    service.user_mapper.update_by_id.assert_not_awaited()

    service.authentication.mobile_taken = AsyncMock(return_value=False)
    await unwrap(AdminUserServiceImpl.bind_verified_mobile)(service, 1024, "13800138001")
    entity = service.user_mapper.update_by_id.await_args.args[0]
    assert entity.id == 1024 and entity.mobile == "13800138001"


@pytest.mark.unit
async def test_import_user_status_update_increments_credential_revision():
    """导入覆盖已有用户的停用或启用状态时，必须与普通状态更新共用逻辑并推进凭据版本。"""
    from inspect import unwrap

    service = AdminUserServiceImpl()
    service.revisions = SimpleNamespace(advance=AsyncMock())
    service.settings = SimpleNamespace(default_password=SecretStr("Initial123!"))
    service.password_policy_settings = SimpleNamespace(force_change_on_import=True)
    service.access_policy = SimpleNamespace(
        protect_owner_account=Mock(), is_owner=Mock(return_value=False)
    )
    service.authentication = SimpleNamespace(
        username_taken=AsyncMock(return_value=False),
        email_taken=AsyncMock(return_value=False),
        mobile_taken=AsyncMock(return_value=False),
    )
    service._validate_dept_list = AsyncMock()
    service._validate_post_list = AsyncMock()
    service._encode_password = AsyncMock(return_value="encoded")
    service.permission_cache = SimpleNamespace(invalidate_user_caches=AsyncMock())
    existing = AdminUserDO(id=10, username="alice", status=StatusEnum.ENABLE.code)
    service.user_mapper = SimpleNamespace(
        select_by_username=AsyncMock(return_value=existing),
        insert=AsyncMock(),
        update_by_id=AsyncMock(),
        update_by_condition=AsyncMock(return_value=1),
    )

    row = UserImportExcelVO(
        username="Alice",
        nickname="爱丽丝",
        status=StatusEnum.DISABLE.code,
    )
    result = await unwrap(AdminUserServiceImpl.import_user_list)(service, [row], True)

    assert result.failure_usernames == {}
    assert result.update_usernames == ["Alice"]
    service.user_mapper.update_by_condition.assert_awaited_once()
    values = service.user_mapper.update_by_condition.await_args.args[0]
    assert values["status"] == StatusEnum.DISABLE.code
    assert "credential_revision" in values
    updated_entity = service.user_mapper.update_by_id.await_args.args[0]
    assert updated_entity.username == "alice"
    assert "status" not in vars(updated_entity)


@pytest.mark.unit
async def test_uniqueness_checks_use_global_primary_reader_not_scoped_mapper():
    """用户名、邮箱、手机号查重均通过受控全局主读，不受受限用户 Mapper 的部门过滤影响。"""
    service = AdminUserServiceImpl()
    service.user_mapper = SimpleNamespace(
        select_by_username=AsyncMock(side_effect=AssertionError("不得用受限 Mapper 查重")),
        select_by_email=AsyncMock(side_effect=AssertionError("不得用受限 Mapper 查重")),
        select_by_mobile=AsyncMock(side_effect=AssertionError("不得用受限 Mapper 查重")),
    )
    service.authentication = SimpleNamespace(
        username_taken=AsyncMock(return_value=True),
        email_taken=AsyncMock(return_value=True),
        mobile_taken=AsyncMock(return_value=True),
    )

    with pytest.raises(ServiceException) as u_err:
        await service._validate_username_unique(10, "Alice")
    assert u_err.value.error_code == ErrorCodeConstants.USER_USERNAME_EXISTS
    service.authentication.username_taken.assert_awaited_once_with("Alice", exclude_user_id=10)

    with pytest.raises(ServiceException) as e_err:
        await service._validate_email_unique(10, "Alice@Example.com")
    assert e_err.value.error_code == ErrorCodeConstants.USER_EMAIL_EXISTS
    service.authentication.email_taken.assert_awaited_once_with(
        "Alice@Example.com", exclude_user_id=10
    )

    with pytest.raises(ServiceException) as m_err:
        await service._validate_mobile_unique(10, "13800138000")
    assert m_err.value.error_code == ErrorCodeConstants.USER_MOBILE_EXISTS
    service.authentication.mobile_taken.assert_awaited_once_with("13800138000", exclude_user_id=10)


@pytest.mark.unit
async def test_import_user_list_rejects_intrabatch_duplicate_contacts_and_case_usernames(
    english_system_translator,
):
    """同一批导入内出现大小写仅不同的重复账号或重复手机号/邮箱时，仅首条成功，后续条目失败。"""
    from inspect import unwrap

    service = AdminUserServiceImpl()
    service.translator = english_system_translator
    service.revisions = SimpleNamespace(advance=AsyncMock())
    service.settings = SimpleNamespace(default_password=SecretStr("Initial123!"))
    service.password_policy_settings = SimpleNamespace(force_change_on_import=True)
    service.access_policy = SimpleNamespace(
        protect_owner_account=Mock(), is_owner=Mock(return_value=False)
    )
    service.authentication = SimpleNamespace(
        username_taken=AsyncMock(return_value=False),
        email_taken=AsyncMock(return_value=False),
        mobile_taken=AsyncMock(return_value=False),
    )
    service._validate_dept_list = AsyncMock()
    service._validate_post_list = AsyncMock()
    service._encode_password = AsyncMock(return_value="encoded")
    service.permission_cache = SimpleNamespace(invalidate_user_caches=AsyncMock())

    inserted: list[AdminUserDO] = []

    async def fake_insert(entity: AdminUserDO):
        entity.id = 100 + len(inserted)
        inserted.append(entity)

    service.user_mapper = SimpleNamespace(
        select_by_username=AsyncMock(return_value=None),
        insert=AsyncMock(side_effect=fake_insert),
        update_by_id=AsyncMock(),
        update_by_condition=AsyncMock(return_value=1),
    )

    rows = [
        UserImportExcelVO(
            username="Alice01",
            nickname="甲",
            mobile="13800138111",
            email="Shared@Example.com",
        ),
        UserImportExcelVO(
            username="alice01",
            nickname="甲大小写冲突",
            mobile="13800138112",
            email="other1@example.com",
        ),
        UserImportExcelVO(
            username="Bob02",
            nickname="乙手机冲突",
            mobile="13800138111",
            email="other2@example.com",
        ),
        UserImportExcelVO(
            username="Carol03",
            nickname="丙邮箱冲突",
            mobile="13800138113",
            email="shared@example.com",
        ),
        UserImportExcelVO(
            username="Dave04",
            nickname="丁空联系方式合法",
            mobile=None,
            email=None,
        ),
        UserImportExcelVO(
            username="Erin05",
            nickname="戊空联系方式合法",
            mobile=None,
            email=None,
        ),
    ]

    result = await unwrap(AdminUserServiceImpl.import_user_list)(service, rows, False)

    assert result.create_usernames == ["Alice01", "Dave04", "Erin05"]
    assert set(result.failure_usernames.keys()) == {"alice01", "Bob02", "Carol03"}
    assert result.failure_usernames == {
        "alice01": "This user already exists.",
        "Bob02": "Mobile number already exists",
        "Carol03": "Email already exists",
    }
    assert [entity.username for entity in inserted] == ["alice01", "dave04", "erin05"]


@pytest.mark.unit
async def test_create_register_and_update_normalize_username_to_lowercase():
    """新增、注册与修改用户均按小写规范值落库，避免区分大小写的库产生同锁异号。"""
    from inspect import unwrap

    service = AdminUserServiceImpl()
    service.access_policy = SimpleNamespace(protect_owner_account=Mock())
    service.revisions = SimpleNamespace(advance=AsyncMock())
    service.settings = SimpleNamespace(user_register_enabled=True)
    service.password_policy = SimpleNamespace(validate_new_password=Mock())
    service.password_policy_settings = SimpleNamespace(force_change_on_admin_create=False)
    service._encode_password = AsyncMock(return_value="encoded")
    service.permission_cache = SimpleNamespace(invalidate_user_caches=AsyncMock())
    service.security_settings = SimpleNamespace(bizlog_enabled=False)
    service._validate_dept_list = AsyncMock()
    service._validate_post_list = AsyncMock()
    service.authentication = SimpleNamespace(
        username_taken=AsyncMock(return_value=False),
        email_taken=AsyncMock(return_value=False),
        mobile_taken=AsyncMock(return_value=False),
    )
    inserted: list[AdminUserDO] = []

    async def capture_insert(entity: AdminUserDO):
        entity.id = 200 + len(inserted)
        inserted.append(entity)

    updated: list[AdminUserDO] = []

    async def capture_update(entity: AdminUserDO):
        updated.append(entity)
        return entity

    existing = AdminUserDO(id=300, username="oldname", nickname="旧昵称", dept_id=None)
    service.user_mapper = SimpleNamespace(
        insert=AsyncMock(side_effect=capture_insert),
        update_by_id=AsyncMock(side_effect=capture_update),
        select_by_id=AsyncMock(return_value=existing),
    )

    await unwrap(AdminUserServiceImpl.create_user)(
        service, UserCreateReqVO(username="MixedUser1", nickname="甲", password="ValidPassword1!")
    )
    await unwrap(AdminUserServiceImpl.register_user)(
        service, AuthRegisterReqVO(username="MixedReg2", nickname="乙", password="ValidPassword1!")
    )
    await unwrap(AdminUserServiceImpl.update_user)(
        service, UserUpdateReqVO(id="300", username="MixedUpd3", nickname="丙")
    )

    assert [row.username for row in inserted] == ["mixeduser1", "mixedreg2"]
    assert updated[0].username == "mixedupd3"


@pytest.mark.unit
async def test_update_user_rejects_password_field_instead_of_silently_clearing():
    """普通修改用户接口收到密码字段时入口与服务层均明确拒绝，不得静默抹除密码继续更新。"""
    from inspect import unwrap

    with pytest.raises(ValidationError):
        UserUpdateReqVO.model_validate(
            {"id": "10", "username": "alice", "nickname": "甲", "password": "NewPassword123!"}
        )
    with pytest.raises(ValidationError):
        UserUpdateReqVO.model_validate(
            {"id": "10", "username": "alice", "nickname": "甲", "password": None}
        )

    service = AdminUserServiceImpl()
    service.access_policy = SimpleNamespace(protect_owner_account=Mock())
    service.revisions = SimpleNamespace(advance=AsyncMock())
    service._validate_user_exists = AsyncMock()
    service.user_mapper = SimpleNamespace(update_by_id=AsyncMock())

    forged = UserUpdateReqVO.model_construct(
        _fields_set={"id", "username", "nickname", "password"},
        id=10,
        username="alice",
        nickname="甲",
    )
    with pytest.raises(IllegalArgumentException):
        await unwrap(AdminUserServiceImpl.update_user)(service, forged)
    service.user_mapper.update_by_id.assert_not_awaited()


@pytest.mark.unit
async def test_audit_label_formatters_preserve_unresolved_id_marker():
    """审计差异格式化查询不到部门或岗位时保留原业务编号并标明未知，不得静默丢失为空串。"""
    service = AdminUserServiceImpl()
    service.dept_service = SimpleNamespace(get_dept=AsyncMock(return_value=None))
    service.post_service = SimpleNamespace(get_post=AsyncMock(return_value=None))

    dept_label = await service._dept_label("2048")
    post_label = await service._post_label("4096")

    assert "2048" in dept_label and dept_label != ""
    assert "4096" in post_label and post_label != ""


@pytest.mark.unit
async def test_user_profile_controller_rejects_missing_user_and_uses_direct_account_id():
    """个人中心读取接口在当前主体不存在时返回用户不存在异常。"""
    security = SimpleNamespace(require=Mock(return_value=SimpleNamespace(account_id="1024")))
    user_service = SimpleNamespace(get_user=AsyncMock(return_value=None))

    with pytest.raises(ServiceException) as error:
        await UserProfileController.get_user_profile(
            user_service=user_service,
            dept_service=SimpleNamespace(get_dept=AsyncMock()),
            post_service=SimpleNamespace(get_post_list=AsyncMock()),
            permission_service=SimpleNamespace(get_user_role_id_list_by_user_id=AsyncMock()),
            role_service=SimpleNamespace(get_role_list_by_ids=AsyncMock()),
            profile_service=SimpleNamespace(get_user_profile=AsyncMock()),
            security=security,
        )
    assert error.value.error_code == ErrorCodeConstants.USER_NOT_EXISTS


@pytest.mark.unit
async def test_admin_user_mapper_empty_role_filter_returns_empty_page_and_count_uses_scalar_one():
    """角色筛选命零人时返回空页不扩大结果；部门计数无分组查询必须走 scalar_one。"""
    mapper = AdminUserMapper()
    mapper.paginate_query = AsyncMock(side_effect=AssertionError("空用户集合不应查全量分页"))

    empty_page = await mapper.select_page(UserPageReqVO(page=1, page_size=10), set(), set())
    assert isinstance(empty_page, PageResult)
    assert empty_page.items == []
    assert empty_page.total == 0

    mapper.read = AsyncMock(return_value=SimpleNamespace(scalar_one=Mock(return_value=3)))
    assert await mapper.select_count_by_dept_id(100) == 3

    mapper.read = AsyncMock(
        return_value=SimpleNamespace(scalar_one=Mock(side_effect=NoResultFound()))
    )
    with pytest.raises(NoResultFound):
        await mapper.select_count_by_dept_id(100)


@pytest.mark.unit
async def test_sqlite_case_insensitive_authentication_and_uniqueness_projection(tmp_path):
    """在区分大小写的 SQLite 上验证大小写无关唯一性与认证查询语义。"""
    db_url = f"sqlite+aiosqlite:///{(tmp_path / 'auth_uniqueness.sqlite').as_posix()}"
    source = DataSourceSettings(
        name="primary",
        url=db_url,
        role="primary",
        weight=100,
        pool=None,
        tls=None,
    )
    values = ConfigFactory.values()["config"]["models"]["database"]
    values.update(
        enabled=True,
        health_check_enabled=False,
        replication_check_enabled=False,
        slow_query_enabled=False,
        sources=[source],
    )
    db_settings = DatabaseSettings.model_validate(values)

    schema_engine = create_async_engine(db_url)
    try:
        async with asyncio.timeout(10):
            async with schema_engine.begin() as conn:
                await conn.run_sync(
                    BaseDO.metadata.create_all, tables=[DeptDO.__table__, AdminUserDO.__table__]
                )
            session_factory = async_sessionmaker(schema_engine, expire_on_commit=False)
            now = datetime(2026, 6, 1, 12, 0)
            async with session_factory() as session:
                session.add(
                    AdminUserDO(
                        id=101,
                        username="alice",
                        password="hashed-password",
                        nickname="爱丽丝",
                        mobile="13800138001",
                        email="Alice@Example.com",
                        status=StatusEnum.ENABLE.code,
                        create_time=now,
                        update_time=now,
                    )
                )
                session.add(
                    AdminUserDO(
                        id=102,
                        username="ALICE",
                        password="hashed-password",
                        nickname="已删账号",
                        status=StatusEnum.ENABLE.code,
                        deleted=True,
                        create_time=now,
                        update_time=now,
                    )
                )
                await session.commit()
    finally:
        async with asyncio.timeout(10):
            await schema_engine.dispose()

    database = SessionProvider(db_settings)
    async with asyncio.timeout(10):
        async with database.lifespan():
            entry = database._transactions.registry.entries["primary"]
            assert isinstance(entry, EngineEntry)
            assert entry.source == source
            assert entry.statement_timeout_seconds == db_settings.pool.timeout_seconds
            assert entry.cleanup_timeout_seconds == db_settings.connect_timeout_seconds
            auth_mapper = SystemAuthenticationMapper(database)

            assert await auth_mapper.username_taken("ALICE") is True
            assert await auth_mapper.username_taken("ALICE", exclude_user_id=101) is False
            assert await auth_mapper.email_taken("alice@example.com") is True
            assert await auth_mapper.email_taken("alice@example.com", exclude_user_id=101) is False
            assert await auth_mapper.mobile_taken("13800138001") is True
            assert await auth_mapper.mobile_taken("13800138001", exclude_user_id=101) is False
            found_by_upper = await auth_mapper.user_by_username("ALICE")
            assert found_by_upper is not None and found_by_upper.id == 101
            found_by_email = await auth_mapper.user_by_email("alice@example.com")
            assert found_by_email is not None and found_by_email.id == 101
            active_rows = await auth_mapper._reader().read(select(AdminUserDO.__table__.c.username))
            assert [row["username"] for row in active_rows] == ["alice"]
            assert (
                _find_case_folding_username_conflicts([row["username"] for row in active_rows])
                == {}
            )
            assert entry.leases == 0


@pytest.mark.unit
async def test_insert_user_with_unset_optional_contact_or_avatar_persists_null():
    """可空列 email、mobile、avatar 未提供或显式传 None 时按 NULL 落库，不误写空串。"""
    engine = create_async_engine("sqlite+aiosqlite:///:memory:")
    try:
        async with engine.begin() as conn:
            await conn.run_sync(
                lambda sync_conn: BaseDO.metadata.create_all(
                    sync_conn, tables=[DeptDO.__table__, AdminUserDO.__table__]
                )
            )
        session_factory = async_sessionmaker(engine, expire_on_commit=False)
        now = datetime(2026, 12, 13, 0, 0, 0)
        async with session_factory() as session:
            session.add(
                AdminUserDO(
                    id=201,
                    username="explicitnone",
                    password="hashed-password",
                    nickname="显式空值",
                    email=None,
                    mobile=None,
                    avatar=None,
                    status=StatusEnum.ENABLE.code,
                    create_time=now,
                    update_time=now,
                )
            )
            session.add(
                AdminUserDO(
                    id=202,
                    username="omittedopt",
                    password="hashed-password",
                    nickname="省略可选列",
                    status=StatusEnum.ENABLE.code,
                    create_time=now,
                    update_time=now,
                )
            )
            await session.commit()
        async with session_factory() as session:
            rows = (
                await session.execute(
                    select(
                        AdminUserDO.__table__.c.id,
                        AdminUserDO.__table__.c.email,
                        AdminUserDO.__table__.c.mobile,
                        AdminUserDO.__table__.c.avatar,
                    ).order_by(AdminUserDO.__table__.c.id)
                )
            ).all()
        assert rows == [(201, None, None, None), (202, None, None, None)]
    finally:
        await engine.dispose()


def _split_sql_values(tuple_body: str) -> list[str]:
    """按顶层逗号拆分单行 VALUES 元组，正确跳过单引号字面量与嵌套括号表达式。"""
    fields: list[str] = []
    current: list[str] = []
    in_string = False
    depth = 0
    index = 0
    length = len(tuple_body)
    while index < length:
        char = tuple_body[index]
        if in_string:
            current.append(char)
            if char == "'":
                if index + 1 < length and tuple_body[index + 1] == "'":
                    current.append("'")
                    index += 1
                else:
                    in_string = False
        elif char == "'":
            in_string = True
            current.append(char)
        elif char == "(":
            depth += 1
            current.append(char)
        elif char == ")":
            depth -= 1
            current.append(char)
        elif char == "," and depth == 0:
            fields.append("".join(current).strip())
            current = []
        else:
            current.append(char)
        index += 1
    if current:
        fields.append("".join(current).strip())
    return fields


def _extract_seed_usernames(sql_text: str) -> list[str]:
    """从方言初始化脚本中解析全部未软删除的 system_users 种子用户名。"""
    pattern = re.compile(
        r"INSERT\s+(?:IGNORE\s+)?INTO\s+[`\"]?system_users[`\"]?\s*\(([^)]+)\)\s*VALUES\s*(.+?);",
        re.IGNORECASE | re.DOTALL,
    )
    usernames: list[str] = []
    for match in pattern.finditer(sql_text):
        columns = [col.strip().strip('`"') for col in match.group(1).split(",")]
        username_idx = columns.index("username")
        deleted_idx = columns.index("deleted") if "deleted" in columns else None
        values_section = match.group(2)
        in_string = False
        depth = 0
        tuple_start: int | None = None
        index = 0
        length = len(values_section)
        while index < length:
            char = values_section[index]
            if in_string:
                if char == "'":
                    if index + 1 < length and values_section[index + 1] == "'":
                        index += 1
                    else:
                        in_string = False
            elif char == "'":
                in_string = True
            elif char == "(":
                if depth == 0:
                    tuple_start = index + 1
                depth += 1
            elif char == ")":
                depth -= 1
                if depth == 0 and tuple_start is not None:
                    row_fields = _split_sql_values(values_section[tuple_start:index])
                    deleted_raw = (
                        row_fields[deleted_idx].strip().lower() if deleted_idx is not None else "0"
                    )
                    if deleted_raw not in {"1", "true", "b'1'"}:
                        raw_username = row_fields[username_idx].strip()
                        assert raw_username.startswith("'") and raw_username.endswith("'"), (
                            f"无法解析用户名常量：{raw_username}"
                        )
                        usernames.append(raw_username[1:-1].replace("''", "'"))
                    tuple_start = None
            index += 1
    return usernames


def _find_case_folding_username_conflicts(usernames: list[str]) -> dict[str, int]:
    counts = Counter(SystemAuthenticationMapper.normalize_username(name) for name in usernames)
    return {name: count for name, count in counts.items() if count > 1}


@pytest.mark.unit
def test_seed_sql_contains_no_case_folding_username_conflicts():
    """逐行解析全部 7 套方言内置用户种子，确认不存在忽略大小写的用户名冲突。"""
    sql_root = Path(__file__).resolve().parents[2] / "dushan-backend" / "sql"
    seed_files = sorted(sql_root.glob("*/system/01_system_data.sql"))
    dialects = {path.parents[1].name for path in seed_files}
    assert dialects == {
        "dm",
        "kingbase",
        "mysql",
        "oceanbase",
        "opengauss",
        "postgresql",
        "tidb",
    }
    for seed_file in seed_files:
        usernames = _extract_seed_usernames(seed_file.read_text(encoding="utf-8"))
        assert len(usernames) >= 2, f"{seed_file} 未解析出足够的用户种子行"
        lowered = [SystemAuthenticationMapper.normalize_username(name) for name in usernames]
        assert "admin" in lowered and "demo" in lowered, (
            f"{seed_file} 缺少预期种子账号：{usernames}"
        )
        conflicts = _find_case_folding_username_conflicts(usernames)
        assert conflicts == {}, f"{seed_file} 存在忽略大小写冲突的种子用户名：{conflicts}"

    synthetic_conflict = """
    INSERT INTO system_users (id, username, deleted) VALUES
    (1, 'Admin', FALSE),
    (2, 'admin', FALSE);
    """
    assert _find_case_folding_username_conflicts(_extract_seed_usernames(synthetic_conflict)) == {
        "admin": 2
    }


async def _run_real_db_user_security_suite(admin_client: AsyncClient, app) -> None:
    """在真实数据库上验证跨部门重号、大小写重号、并发查重、导入停用再启用与旧会话失效。"""
    suffix = uuid4().hex[:6]

    # 1. 种子盘点：通过受控认证主读核验现存有效账号中不存在忽略大小写的重复用户名。
    database = app.state.database
    application = app.state.application_context
    with application.execution(), database.scope():
        auth_mapper = application.container.get(SystemAuthenticationMapper)
        active_rows = await auth_mapper._reader().read(select(AdminUserDO.__table__.c.username))
        assert active_rows, "现存有效账号为空"
        conflicts = _find_case_folding_username_conflicts([row["username"] for row in active_rows])
        assert conflicts == {}, f"存在忽略大小写冲突的存量账号：{conflicts}"

    # 2. 创建两个独立部门及一个受部门数据权限限制的操作员（仅可见部门 A）。
    dept_a_resp = (
        await admin_client.post(
            "/admin-api/system/dept/create",
            json={"name": f"部门A{suffix}", "parentId": "0", "sort": 1, "status": 1},
        )
    ).json()
    assert dept_a_resp["code"] == 0, dept_a_resp
    dept_a = dept_a_resp["data"]

    dept_b_resp = (
        await admin_client.post(
            "/admin-api/system/dept/create",
            json={"name": f"部门B{suffix}", "parentId": "0", "sort": 2, "status": 1},
        )
    ).json()
    assert dept_b_resp["code"] == 0, dept_b_resp
    dept_b = dept_b_resp["data"]

    # 在部门 B 创建带手机和邮箱的目标用户。
    shared_mobile = f"139{int(suffix, 16) % 100000000:08d}"
    shared_email = f"shared{suffix}@example.com"
    dept_b_user_resp = (
        await admin_client.post(
            "/admin-api/system/user/create",
            json={
                "username": f"Target{suffix}",
                "nickname": "部门B目标",
                "password": "TargetPass123!",
                "deptId": dept_b,
                "mobile": shared_mobile,
                "email": shared_email,
            },
        )
    ).json()
    assert dept_b_user_resp["code"] == 0, dept_b_user_resp
    dept_b_user_id = dept_b_user_resp["data"]

    # 大小写不同同名账号必须被拒绝（区分大小写的 PostgreSQL 与 MySQL 一致）。
    dup_case = (
        await admin_client.post(
            "/admin-api/system/user/create",
            json={
                "username": f"target{suffix}",
                "nickname": "大小写重名",
                "password": "TargetPass123!",
                "deptId": dept_a,
            },
        )
    ).json()
    assert dup_case["code"] == ErrorCodeConstants.USER_USERNAME_EXISTS.code, dup_case

    # 3. 给部门 A 操作员仅授予本部门可见权限，验证跨部门重号被受控全局主读拒绝。
    role_resp = (
        await admin_client.post(
            "/admin-api/system/permission/role/create",
            json={"name": f"部管{suffix}", "code": f"deptmgr{suffix}", "sort": 1},
        )
    ).json()
    assert role_resp["code"] == 0, role_resp
    role_id = role_resp["data"]

    role_detail = (
        await admin_client.get("/admin-api/system/permission/role/get", params={"id": role_id})
    ).json()["data"]
    scope_resp = (
        await admin_client.post(
            "/admin-api/system/permission/assign-role-data-scope",
            json={
                "roleId": role_id,
                "dataScope": 3,
                "authorizationRevision": role_detail["authorizationRevision"],
            },
        )
    ).json()
    assert scope_resp["code"] == 0, scope_resp

    menus = (await admin_client.get("/admin-api/system/permission/menu/list")).json()["data"]
    user_menu_ids = [
        item["id"]
        for item in menus
        if item["permission"] in {"system:user:query", "system:user:create"}
    ]
    assert len(user_menu_ids) == 2, user_menu_ids
    role_menus = (
        await admin_client.get(
            "/admin-api/system/permission/list-role-menus", params={"roleId": role_id}
        )
    ).json()["data"]
    assign_menus = (
        await admin_client.post(
            "/admin-api/system/permission/assign-role-menu",
            json={
                "roleId": role_id,
                "menuIds": user_menu_ids,
                "authorizationRevision": role_menus["authorizationRevision"],
            },
        )
    ).json()
    assert assign_menus["code"] == 0, assign_menus

    operator_name = f"op{suffix}"
    op_resp = (
        await admin_client.post(
            "/admin-api/system/user/create",
            json={
                "username": operator_name,
                "nickname": "部门A操作员",
                "password": "OpPassword123!",
                "deptId": dept_a,
            },
        )
    ).json()
    assert op_resp["code"] == 0, op_resp
    op_id = op_resp["data"]

    op_roles = (
        await admin_client.get(
            "/admin-api/system/permission/list-user-roles", params={"userId": op_id}
        )
    ).json()["data"]
    assign_op = (
        await admin_client.post(
            "/admin-api/system/permission/assign-user-role",
            json={
                "userId": op_id,
                "roleIds": [role_id],
                "authorizationRevision": op_roles["authorizationRevision"],
            },
        )
    ).json()
    assert assign_op["code"] == 0, assign_op

    async with AsyncClient(
        transport=ASGITransport(app=app), base_url="http://testserver"
    ) as op_cli:
        op_login = (
            await op_cli.post(
                "/admin-api/system/auth/login",
                json={"username": operator_name.upper(), "password": "OpPassword123!"},
            )
        ).json()
        assert op_login["code"] == 0, op_login
        op_cli.headers["Authorization"] = "Bearer " + op_login["data"]["accessToken"]

        # 确认部门 B 用户对操作员不可见，但重号与重邮箱仍被全局主读拦截。
        invisible = (
            await op_cli.get("/admin-api/system/user/get", params={"id": dept_b_user_id})
        ).json()
        assert invisible["code"] == 0 and invisible["data"] is None

        dup_mobile = (
            await op_cli.post(
                "/admin-api/system/user/create",
                json={
                    "username": f"xmob{suffix}",
                    "nickname": "跨部门重号",
                    "password": "ValidPassword123!",
                    "deptId": dept_a,
                    "mobile": shared_mobile,
                },
            )
        ).json()
        assert dup_mobile["code"] == ErrorCodeConstants.USER_MOBILE_EXISTS.code, dup_mobile

        dup_email = (
            await op_cli.post(
                "/admin-api/system/user/create",
                json={
                    "username": f"xmail{suffix}",
                    "nickname": "跨部门重邮",
                    "password": "ValidPassword123!",
                    "deptId": dept_a,
                    "email": shared_email.upper(),
                },
            )
        ).json()
        assert dup_email["code"] == ErrorCodeConstants.USER_EMAIL_EXISTS.code, dup_email

    # 4. 并发查重：两条并发新建共用同一手机号，仅一条成功。
    race_mobile = f"137{int(suffix, 16) % 100000000:08d}"
    race_results = await asyncio.gather(
        admin_client.post(
            "/admin-api/system/user/create",
            json={
                "username": f"racea{suffix}",
                "nickname": "并发甲",
                "password": "ValidPassword123!",
                "mobile": race_mobile,
            },
        ),
        admin_client.post(
            "/admin-api/system/user/create",
            json={
                "username": f"raceb{suffix}",
                "nickname": "并发乙",
                "password": "ValidPassword123!",
                "mobile": race_mobile,
            },
        ),
    )
    race_codes = sorted(item.json()["code"] for item in race_results)
    assert race_codes == [0, ErrorCodeConstants.USER_MOBILE_EXISTS.code], race_codes

    # 5. 导入停用 -> 再启用 -> 旧会话失效。
    session_user = f"sess{suffix}"
    session_user_resp = (
        await admin_client.post(
            "/admin-api/system/user/create",
            json={
                "username": session_user,
                "nickname": "会话用户",
                "password": "SessionPass123!",
                "deptId": dept_a,
            },
        )
    ).json()
    assert session_user_resp["code"] == 0, session_user_resp
    session_user_id = session_user_resp["data"]

    async with AsyncClient(transport=ASGITransport(app=app), base_url="http://testserver") as u_cli:
        u_login = (
            await u_cli.post(
                "/admin-api/system/auth/login",
                json={"username": session_user, "password": "SessionPass123!"},
            )
        ).json()
        assert u_login["code"] == 0, u_login
        old_token = u_login["data"]["accessToken"]

        with application.execution(), database.scope():
            before_user = await auth_mapper.user_by_id(int(session_user_id))
        assert before_user is not None
        before_revision = before_user.credential_revision

        xlsx_bytes = _make_import_xlsx(
            [[session_user.upper(), "会话用户", dept_a, None, None, "男", "关闭"]]
        )
        imp = (
            await admin_client.post(
                "/admin-api/system/user/import",
                data={"updateSupport": "true"},
                files={
                    "file": (
                        "disable.xlsx",
                        xlsx_bytes,
                        "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
                    )
                },
            )
        ).json()
        assert imp["code"] == 0 and imp["data"]["failureUsernames"] == {}, imp

        # 在调用 update-status 重新启用前先核验导入停用本身已递增 credential_revision。
        with application.execution(), database.scope():
            disabled_user = await auth_mapper.user_by_id(int(session_user_id))
        assert disabled_user is not None
        assert disabled_user.status == StatusEnum.DISABLE.code
        assert disabled_user.credential_revision == before_revision + 1

        reenable = (
            await admin_client.put(
                "/admin-api/system/user/update-status",
                json={"id": session_user_id, "status": StatusEnum.ENABLE.code},
            )
        ).json()
        assert reenable["code"] == 0, reenable

        stale_profile = (
            await u_cli.get(
                "/admin-api/system/user/profile/get",
                headers={"Authorization": "Bearer " + old_token},
            )
        ).json()
        assert stale_profile["code"] != 0, stale_profile

    # 6. 昵称更新与调岗交错：只发变动字段不覆盖已变更部门和岗位。
    post_resp = (
        await admin_client.post(
            "/admin-api/system/dept/post/create",
            json={"name": f"岗位{suffix}", "code": f"post{suffix}", "sort": 1, "status": 1},
        )
    ).json()
    assert post_resp["code"] == 0, post_resp
    post_id = post_resp["data"]

    transfer = (
        await admin_client.put(
            "/admin-api/system/user/update",
            json={
                "id": session_user_id,
                "username": session_user,
                "nickname": "会话用户",
                "deptId": dept_b,
                "postIds": [post_id],
            },
        )
    ).json()
    assert transfer["code"] == 0, transfer

    nickname_only = (
        await admin_client.put(
            "/admin-api/system/user/update",
            json={"id": session_user_id, "username": session_user, "nickname": "仅改昵称"},
        )
    ).json()
    assert nickname_only["code"] == 0, nickname_only

    latest = (
        await admin_client.get("/admin-api/system/user/get", params={"id": session_user_id})
    ).json()["data"]
    assert latest["nickname"] == "仅改昵称"
    assert latest["deptId"] == dept_b
    assert latest["postIds"] == [post_id]


@pytest.fixture(scope="module")
def system_settings_overrides():
    return {"default_password": "ImportInit123!"}


@pytest.mark.asyncio(loop_scope="module")
async def test_mysql_user_uniqueness_import_and_interleaved_update(admin_client, system_app):
    await _run_real_db_user_security_suite(admin_client, system_app)


_TARGETS_PATH = (
    os.environ["DUSHAN_BUSINESS_DATABASE_TARGETS"]
    if "DUSHAN_BUSINESS_DATABASE_TARGETS" in os.environ
    else None
)
_USER_MULTIDB_TARGETS = (
    [row for row in load_multidb_targets(_TARGETS_PATH) if row["name"] in {"mysql", "postgresql"}]
    if _TARGETS_PATH is not None
    else [{"name": "unconfigured", "url": ""}]
)


@pytest.mark.asyncio(loop_scope="class")
class TestUserUniquenessAndImportMultidb:
    """复用共享归属夹具在真实 MySQL 与区分大小写的 PostgreSQL 上验证用户唯一性与导入安全。"""

    __test__ = bool(_USER_MULTIDB_TARGETS)

    @pytest_asyncio.fixture(
        scope="class",
        loop_scope="class",
        params=_USER_MULTIDB_TARGETS,
        ids=[row["name"] for row in _USER_MULTIDB_TARGETS],
    )
    @classmethod
    async def user_multidb_database(cls, request, tmp_path_factory):
        multidb = _load_multidb_business_cls()
        async with multidb._business_database(request, tmp_path_factory) as database:
            yield database

    @pytest_asyncio.fixture(scope="class", loop_scope="class")
    @classmethod
    async def user_multidb_app(cls, user_multidb_database, tmp_path_factory):
        if "DUSHAN_SYSTEM_RESOURCES" not in os.environ:
            pytest.skip("需要 Redis 资源清单 DUSHAN_SYSTEM_RESOURCES")
        root = Path(__file__).resolve().parents[2]
        _, url, _, _ = user_multidb_database
        with owned_redis_database(
            resource_value=os.environ["DUSHAN_SYSTEM_RESOURCES"],
            db=13,
            purpose="multidb_user_security_redis",
            repo_root=root,
        ) as (resources, _, _):
            folder = tmp_path_factory.mktemp("multidb-user-security")
            values = ConfigFactory.values()
            values["modules"]["enabled"] = ["framework", "system", "infra"]
            values["server"]["reload"] = False
            values["banner"]["enabled"] = False
            values["log"].update(enable_file_overall=False, console_level="WARNING")
            values["page"]["fetch_all_enabled"] = True
            models = values["config"]["models"]
            models["database"].update(
                enabled=True,
                health_check_enabled=False,
                dynamic_enabled=True,
                id_strategy="snowflake",
                snowflake_machine_id=936,
                sources=[
                    dict(name="primary", url=url, role="primary", weight=100, pool=None, tls=None)
                ],
            )
            models["cache"].update(
                enabled=True,
                host="127.0.0.1",
                port=resources["redis_port"],
                clients=[dict(name="default", db=13)],
            )
            models["security"].update(enabled=True, permission_cache_enabled=True)
            models["data_permission"].update(enabled=True, cache_enabled=True)
            models["protection"]["enabled"] = True
            models["qr_login"]["enabled"] = False
            models["system"].update(
                default_password="ImportInit123!",
                workload_credential=uuid4().hex + uuid4().hex,
                message_signing_key=uuid4().hex + uuid4().hex,
                sms_callback_token=uuid4().hex + uuid4().hex,
                refresh_cookie_secure=False,
                allowed_origins=["http://testserver"],
            )
            (folder / "application.yaml").write_text(
                yaml.safe_dump(values, allow_unicode=True), encoding="utf-8"
            )
            app = StarterServer.create_app(base_dir=folder, app_env="dev", environ={})
            async with app.router.lifespan_context(app):
                yield app

    @pytest_asyncio.fixture(scope="class", loop_scope="class")
    @classmethod
    async def user_multidb_client(cls, user_multidb_app):
        multidb = _load_multidb_business_cls()
        async with multidb._business_client(user_multidb_app) as client:
            yield client

    async def test_cross_dept_uniqueness_case_folding_and_import_session_revocation(
        self, user_multidb_client, user_multidb_app
    ):
        await _run_real_db_user_security_suite(user_multidb_client, user_multidb_app)
