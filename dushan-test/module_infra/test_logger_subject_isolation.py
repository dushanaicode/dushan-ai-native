from contextlib import asynccontextmanager
from datetime import UTC, datetime, timedelta
from io import BytesIO
from types import SimpleNamespace
from uuid import uuid4

import pytest
from openpyxl import load_workbook
from sqlalchemy import Column, Integer, MetaData, String, Table, delete, insert, select, update
from sqlalchemy.ext.asyncio import create_async_engine

from fixtures.config_factory import ConfigFactory
from framework.common.enums import UserTypeEnum
from framework.common.exception import ServiceException
from framework.common.page import PageSettings
from framework.starter_cache.core.cache_handler import CacheHandler
from framework.starter_data_permission.config.data_permission_settings import DataPermissionSettings
from framework.starter_data_permission.core.data_permission_policy import DataPermissionPolicy
from framework.starter_data_permission.core.data_permission_registry import DataPermissionRegistry
from framework.starter_data_permission.core.data_permission_service import DataPermissionService
from framework.starter_data_permission.definitions.enums.data_scope import DataScope
from framework.starter_data_permission.model.data_permission_model import DataPermissionModel
from framework.starter_data_permission.model.data_scope_rule import DataScopeRule
from framework.starter_database.pagination.sql_paginator import SqlPaginator
from framework.starter_excel.config.excel_settings import ExcelSettings
from framework.starter_excel.public import ExcelWriter
from framework.starter_security.config.security_settings import SecuritySettings
from framework.starter_security.context.security_context import SecurityContext
from framework.starter_security.core.opaque_token import OpaqueToken
from framework.starter_security.core.security_service import SecurityService
from framework.starter_security.definitions.enums.security_realm import SecurityRealm
from framework.starter_security.model.login_session import LoginSession
from framework.starter_security.model.permission_snapshot import PermissionSnapshot
from framework.starter_security.model.workload_identity import WorkloadIdentity
from framework.starter_web.public import FileResult, RoutePolicy
from module_infra.controller.admin.logger.api_access_log_controller import ApiAccessLogController
from module_infra.controller.admin.logger.api_error_log_controller import ApiErrorLogController
from module_infra.controller.admin.logger.vo.api_access_log.api_access_log_export_req_vo import (
    ApiAccessLogExportReqVO,
)
from module_infra.controller.admin.logger.vo.api_access_log.api_access_log_page_req_vo import (
    ApiAccessLogPageReqVO,
)
from module_infra.controller.admin.logger.vo.api_error_log.api_error_log_export_req_vo import (
    ApiErrorLogExportReqVO,
)
from module_infra.controller.admin.logger.vo.api_error_log.api_error_log_page_req_vo import (
    ApiErrorLogPageReqVO,
)
from module_infra.controller.admin.logger.vo.api_error_log.api_error_log_update_status_req_vo import (
    ApiErrorLogUpdateStatusReqVO,
)
from module_infra.dal.dataobject.logger.api_access_log_do import ApiAccessLogDO
from module_infra.dal.dataobject.logger.api_error_log_do import ApiErrorLogDO
from module_infra.dal.mapper.logger.api_access_log_mapper import ApiAccessLogMapper
from module_infra.dal.mapper.logger.api_error_log_mapper import ApiErrorLogMapper
from module_infra.definitions.constants.error_code_constants import ErrorCodeConstants
from module_infra.definitions.enums.logger.api_error_log_process_status_enum import (
    ApiErrorLogProcessStatusEnum,
)
from module_infra.service.logger.api_access_log_service_impl import ApiAccessLogServiceImpl
from module_infra.service.logger.api_error_log_service_impl import ApiErrorLogServiceImpl
from module_infra.spi.logger.dto.api_access_log_create_req_dto import ApiAccessLogCreateReqDTO
from module_infra.spi.logger.dto.api_error_log_create_req_dto import ApiErrorLogCreateReqDTO
from server.starter_server import StarterServer


class _LoggerExemptions:
    async def authorize(self, identity, resource, operation, reason):
        return isinstance(identity, WorkloadIdentity)

    async def workload_actions(self, identity, capability):
        if capability == "infra.log.write":
            return {
                "infra_api_access_log": frozenset({"insert"}),
                "infra_api_error_log": frozenset({"insert"}),
            }
        if capability == "infra.log.access.clean":
            return {"infra_api_access_log": frozenset({"select", "delete"})}
        if capability == "infra.log.error.clean":
            return {"infra_api_error_log": frozenset({"select", "delete"})}
        return {}

    async def workload_resources(self, identity, capability):
        return await self.workload_actions(identity, capability)


class _DummyDictProvider:
    async def get_dict_data_map(self, dict_type: str):
        return {"1": "查询"}

    async def get_dict_label(self, dict_type: str, value):
        return str(value)

    async def get_dict_value(self, dict_type: str, label: str):
        return label


async def _collect_streaming_bytes(response) -> bytes:
    chunks = []
    async for chunk in response.body_iterator:
        chunks.append(chunk if isinstance(chunk, bytes) else chunk.encode("utf-8"))
    return b"".join(chunks)


def _excel_data_rows(raw_bytes: bytes) -> list[tuple]:
    workbook = load_workbook(BytesIO(raw_bytes), read_only=True)
    try:
        rows = list(workbook.active.iter_rows(values_only=True))
        return rows[1:]
    finally:
        workbook.close()


@pytest.fixture
async def logger_isolation_env(config_dir, tmp_path):
    """用真实 ApiAccessLogDO/ApiErrorLogDO、Mapper、Service、Controller 与 DataPermissionPolicy 构建隔离测试环境。"""
    suffix = uuid4().hex[:8]
    meta = MetaData()
    rules = Table(
        f"test_rules_{suffix}",
        meta,
        Column("id", String(32), primary_key=True),
        Column("member", String(64)),
        Column("scope", Integer),
    )
    members = Table(
        f"test_members_{suffix}",
        meta,
        Column("id", Integer, primary_key=True),
        Column("member", String(64)),
        Column("department", String(64)),
        Column("parent", String(64), nullable=True),
    )
    revisions = Table(
        f"test_revisions_{suffix}",
        meta,
        Column("member", String(64), primary_key=True),
        Column("revision", String(64)),
    )
    url = f"sqlite+aiosqlite:///{(tmp_path / 'logger_iso.sqlite').as_posix()}"
    source = dict(name="primary", url=url, role="primary", weight=100, pool=None, tls=None)
    app = StarterServer.create_app(
        base_dir=config_dir(
            {
                "banner": {"enabled": False},
                "config": {
                    "models": {
                        "cache": {"enabled": False},
                        "database": {
                            "enabled": True,
                            "health_check_enabled": False,
                            "slow_query_enabled": False,
                            "sources": [source],
                        },
                    }
                },
            }
        ),
        environ={},
    )
    schema = create_async_engine(url)
    try:
        async with schema.begin() as conn:
            await conn.run_sync(
                lambda sync_conn: (
                    ApiAccessLogDO.__table__.create(sync_conn, checkfirst=True),
                    ApiErrorLogDO.__table__.create(sync_conn, checkfirst=True),
                    meta.create_all(sync_conn),
                )
            )
            await conn.execute(
                insert(members),
                [
                    dict(id=1, member="101", department="d1", parent=None),
                    dict(id=2, member="102", department="d1", parent=None),
                    dict(id=3, member="201", department="d2", parent=None),
                ],
            )
        async with app.router.lifespan_context(app):
            application = app.state.application_context
            database = app.state.database
            tokens: dict[str, LoginSession] = {}
            revisions_map: dict[str, str] = {}

            class _Tokens:
                async def resolve(self, digest, **kwargs):
                    return tokens.get(digest)

            class _Perms:
                async def snapshot(self, identity, *, binding):
                    return PermissionSnapshot(
                        binding=binding,
                        revision=identity.authorization_revision,
                        permissions=frozenset(
                            {
                                "infra:logger:api-access-log:query",
                                "infra:logger:api-access-log:export",
                                "infra:logger:api-error-log:query",
                                "infra:logger:api-error-log:export",
                                "infra:logger:api-error-log:update-status",
                            }
                        ),
                        roles=frozenset(),
                    )

            class _Provider:
                async def rules(self, identity):
                    async with database.read_session(force_primary=True) as session:
                        rows = (
                            (
                                await session.execute(
                                    select(rules).where(rules.c.member == identity.account_id)
                                )
                            )
                            .mappings()
                            .all()
                        )
                    return tuple(DataScopeRule(scope=DataScope.from_code(r["scope"])) for r in rows)

                async def descendants(self, identity, department_id):
                    return frozenset()

                async def users(self, identity, department_ids):
                    async with database.read_session(force_primary=True) as session:
                        return frozenset(
                            (
                                await session.scalars(
                                    select(members.c.member).where(
                                        members.c.department.in_(department_ids)
                                    )
                                )
                            ).all()
                        )

                async def revision(self, identity):
                    async with database.read_session(force_primary=True) as session:
                        return await session.scalar(
                            select(revisions.c.revision).where(
                                revisions.c.member == identity.account_id
                            )
                        )

            with application.execution():
                context = application.container.get(SecurityContext)
                cache = application.container.get(CacheHandler)
                files = application.container.get(FileResult)
            dp_service = DataPermissionService(
                DataPermissionSettings.model_validate(
                    {
                        **ConfigFactory.values()["config"]["models"]["data_permission"],
                        "enabled": True,
                        "cache_enabled": False,
                    }
                ),
                context,
                _Provider(),
                cache,
            )
            dp_service.exemptions = _LoggerExemptions()
            security = SecurityService(
                SecuritySettings.model_validate(
                    {
                        **ConfigFactory.values()["config"]["models"]["security"],
                        "enabled": True,
                        "domains": ["admin", "member"],
                        "default_domain": "admin",
                    }
                ),
                _Tokens(),
                _Perms(),
                cache,
                context,
            )
            registry = DataPermissionRegistry(
                [
                    ApiAccessLogDO,
                    ApiErrorLogDO,
                    DataPermissionModel(rules, True),
                    DataPermissionModel(members, True),
                    DataPermissionModel(revisions, True),
                ]
            )
            policy = DataPermissionPolicy(registry, dp_service)
            await security.open(data_access=dp_service)

            @asynccontextmanager
            async def workload_scope(capability: str):
                identity = WorkloadIdentity(
                    application_id=security.settings.application_id,
                    domain=security.settings.default_domain,
                    service_id="module_infra",
                    audience=security.settings.application_id,
                    capabilities=frozenset({capability}),
                    expires_at=datetime.now(UTC) + timedelta(minutes=5),
                )
                with context._scope():
                    context._install_workload(identity)
                    async with dp_service.enter(identity, capability=capability):
                        yield

            page_settings = PageSettings.model_validate(
                {**ConfigFactory.values()["page"], "fetch_all_enabled": True}
            )
            excel_writer = ExcelWriter(
                ExcelSettings.model_validate(ConfigFactory.values()["config"]["models"]["excel"]),
                page_settings,
            )
            paginator = SqlPaginator(page_settings)
            access_mapper = ApiAccessLogMapper()
            access_mapper.session_provider = database
            access_mapper.paginator = paginator
            error_mapper = ApiErrorLogMapper()
            error_mapper.session_provider = database
            error_mapper.paginator = paginator

            access_service = ApiAccessLogServiceImpl()
            access_service.api_access_log_mapper = access_mapper
            access_service.workloads = SimpleNamespace(scope=workload_scope)
            access_service.database = database

            error_service = ApiErrorLogServiceImpl()
            error_service.api_error_log_mapper = error_mapper
            error_service.workloads = SimpleNamespace(scope=workload_scope)
            error_service.database = database

            async def set_scope(member: str, scope: DataScope):
                prev = revisions_map.get(member)
                rev = "1" if prev is None else str(int(prev) + 1)
                with application.execution():
                    async with database.transaction() as session:
                        await session.execute(delete(rules).where(rules.c.member == member))
                        await session.execute(
                            insert(rules).values(id=uuid4().hex, member=member, scope=scope.code)
                        )
                        if prev is None:
                            await session.execute(
                                insert(revisions).values(member=member, revision=rev)
                            )
                        else:
                            await session.execute(
                                update(revisions)
                                .where(revisions.c.member == member)
                                .values(revision=rev)
                            )
                revisions_map[member] = rev

            @asynccontextmanager
            async def as_admin(account_id: str, dept_id: str = "d1"):
                token = OpaqueToken.generate()
                session = LoginSession(
                    application_id=security.settings.application_id,
                    domain="admin",
                    token_digest=OpaqueToken.digest(token),
                    session_id=uuid4().hex,
                    family_id=uuid4().hex,
                    account_id=account_id,
                    realm=SecurityRealm.ACCOUNT,
                    expires_at=datetime.now(UTC) + timedelta(minutes=10),
                    revoked=False,
                    account_enabled=True,
                    credential_revision=1,
                    current_credential_revision=1,
                    authorization_revision=revisions_map[account_id],
                    scopes=frozenset(),
                    dept_id=dept_id,
                )
                tokens[session.token_digest] = session
                route = RoutePolicy(
                    realm=SecurityRealm.ACCOUNT,
                    domain="admin",
                    permissions=("infra:logger:api-access-log:query",),
                )
                with application.execution():
                    async with security.authorized(token, route):
                        yield

            with database.use_session_policy(policy):
                try:
                    yield SimpleNamespace(
                        application=application,
                        database=database,
                        context=context,
                        schema=schema,
                        access_service=access_service,
                        error_service=error_service,
                        excel_writer=excel_writer,
                        files=files,
                        workload_scope=workload_scope,
                        set_scope=set_scope,
                        as_admin=as_admin,
                    )
                finally:
                    await security.close()
                    await dp_service.close()
    finally:
        await schema.dispose()


async def test_api_logs_enforce_subject_type_isolation_across_page_export_process_and_cleanup(
    logger_isolation_env,
):
    """访问日志与错误日志在分页、导出和错误处理入口一致按主体类型和编号共同授权，保留全量与清理能力。"""
    env = logger_isolation_env
    now = datetime.now(UTC).replace(tzinfo=None)
    subjects = [
        (101, UserTypeEnum.ADMIN.code, "/admin/101"),
        (101, UserTypeEnum.MEMBER.code, "/member/101"),
        (101, UserTypeEnum.CLIENT.code, "/client/101"),
        (None, 0, "/anon"),
        (102, UserTypeEnum.ADMIN.code, "/admin/102"),
        (102, UserTypeEnum.MEMBER.code, "/member/102"),
        (201, UserTypeEnum.ADMIN.code, "/admin/201"),
    ]
    with env.application.execution():
        for user_id, user_type, url in subjects:
            await env.access_service.create_api_access_log(
                ApiAccessLogCreateReqDTO(
                    trace_id="trace-" + url,
                    user_id=user_id,
                    user_type=user_type,
                    application_name="test-app",
                    request_method="GET",
                    request_url=url,
                    user_ip="127.0.0.1",
                    user_agent="pytest",
                    operate_module="logger",
                    operate_name="query",
                    operate_type=1,
                    begin_time=now,
                    end_time=now,
                    duration=5,
                    result_code=0,
                    result_msg="",
                )
            )
            await env.error_service.create_api_error_log(
                ApiErrorLogCreateReqDTO(
                    trace_id="err-" + url,
                    user_id=user_id,
                    user_type=user_type,
                    application_name="test-app",
                    request_method="GET",
                    request_url=url,
                    request_params={},
                    user_ip="127.0.0.1",
                    user_agent="pytest",
                    exception_time=now,
                    exception_name="RuntimeError",
                    exception_message="boom",
                    exception_root_cause_message="",
                    exception_stack_trace="trace",
                    exception_class_name="builtins",
                    exception_file_name="x.py",
                    exception_method_name="f",
                    exception_line_number=1,
                )
            )

    async with env.schema.connect() as conn:
        error_id_by_url = {
            row.request_url: row.id
            for row in (
                await conn.execute(select(ApiErrorLogDO.id, ApiErrorLogDO.request_url))
            ).all()
        }

    excel_writer = env.excel_writer
    files = env.files
    dicts = _DummyDictProvider()

    # 1. SELF 范围（管理员 101）：同号会员/客户端、匿名、同部门与异部门管理员全部不可见不可导出不可处理
    await env.set_scope("101", DataScope.SELF)
    async with env.as_admin("101", dept_id="d1"):
        access_page = await ApiAccessLogController.get_api_access_log_page(
            ApiAccessLogPageReqVO(page=1, page_size=50), env.access_service
        )
        assert [item.request_url for item in access_page.data.items] == ["/admin/101"]

        for forbidden_type in (0, UserTypeEnum.MEMBER.code, UserTypeEnum.CLIENT.code):
            narrowed = await ApiAccessLogController.get_api_access_log_page(
                ApiAccessLogPageReqVO(page=1, page_size=50, user_type=forbidden_type),
                env.access_service,
            )
            assert narrowed.data.total == 0
            assert narrowed.data.items == []

        access_export = await ApiAccessLogController.export_api_access_log_excel(
            ApiAccessLogExportReqVO(fields=["request_url", "user_type"]),
            env.access_service,
            excel_writer,
            files,
            dicts,
        )
        assert _excel_data_rows(await _collect_streaming_bytes(access_export)) == [
            ("管理员", "/admin/101")
        ]

        error_page = await ApiErrorLogController.get_api_error_log_page(
            ApiErrorLogPageReqVO(page=1, page_size=50), env.error_service
        )
        assert [item.request_url for item in error_page.data.items] == ["/admin/101"]

        error_export = await ApiErrorLogController.export_api_error_log_excel(
            ApiErrorLogExportReqVO(fields=["request_url", "user_type"]),
            env.error_service,
            excel_writer,
            files,
        )
        assert _excel_data_rows(await _collect_streaming_bytes(error_export)) == [
            ("管理员", "/admin/101")
        ]

        for blocked_url in (
            "/member/101",
            "/client/101",
            "/anon",
            "/admin/102",
            "/member/102",
            "/admin/201",
        ):
            with pytest.raises(ServiceException) as caught:
                await ApiErrorLogController.update_api_error_log_status(
                    ApiErrorLogUpdateStatusReqVO(
                        id=str(error_id_by_url[blocked_url]),
                        process_status=ApiErrorLogProcessStatusEnum.DONE.code,
                    ),
                    env.error_service,
                    env.context,
                )
            assert caught.value.error_code == ErrorCodeConstants.API_ERROR_LOG_NOT_FOUND

        updated = await ApiErrorLogController.update_api_error_log_status(
            ApiErrorLogUpdateStatusReqVO(
                id=str(error_id_by_url["/admin/101"]),
                process_status=ApiErrorLogProcessStatusEnum.DONE.code,
            ),
            env.error_service,
            env.context,
        )
        assert updated.data is True

    async with env.schema.connect() as conn:
        statuses = {
            row.request_url: (row.process_status, row.process_user_id)
            for row in (
                await conn.execute(
                    select(
                        ApiErrorLogDO.request_url,
                        ApiErrorLogDO.process_status,
                        ApiErrorLogDO.process_user_id,
                    )
                )
            ).all()
        }
    assert statuses["/admin/101"] == (ApiErrorLogProcessStatusEnum.DONE.code, 101)
    for untouched in (
        "/member/101",
        "/client/101",
        "/anon",
        "/admin/102",
        "/member/102",
        "/admin/201",
    ):
        assert statuses[untouched] == (ApiErrorLogProcessStatusEnum.INIT.code, None)

    # 2. DEPT_ONLY 范围（管理员 101 属部门 d1，含同部门 102）：仅见 101/102 的管理员日志，零会员/客户端/异部门
    await env.set_scope("101", DataScope.DEPT_ONLY)
    async with env.as_admin("101", dept_id="d1"):
        dept_access = await ApiAccessLogController.get_api_access_log_page(
            ApiAccessLogPageReqVO(page=1, page_size=50), env.access_service
        )
        assert sorted(item.request_url for item in dept_access.data.items) == [
            "/admin/101",
            "/admin/102",
        ]

        dept_export = await ApiErrorLogController.export_api_error_log_excel(
            ApiErrorLogExportReqVO(fields=["request_url", "user_type"]),
            env.error_service,
            excel_writer,
            files,
        )
        assert sorted(_excel_data_rows(await _collect_streaming_bytes(dept_export))) == [
            ("管理员", "/admin/101"),
            ("管理员", "/admin/102"),
        ]

        with pytest.raises(ServiceException) as caught:
            await ApiErrorLogController.update_api_error_log_status(
                ApiErrorLogUpdateStatusReqVO(
                    id=str(error_id_by_url["/member/102"]),
                    process_status=ApiErrorLogProcessStatusEnum.DONE.code,
                ),
                env.error_service,
                env.context,
            )
        assert caught.value.error_code == ErrorCodeConstants.API_ERROR_LOG_NOT_FOUND

        dept_updated = await ApiErrorLogController.update_api_error_log_status(
            ApiErrorLogUpdateStatusReqVO(
                id=str(error_id_by_url["/admin/102"]),
                process_status=ApiErrorLogProcessStatusEnum.DONE.code,
            ),
            env.error_service,
            env.context,
        )
        assert dept_updated.data is True

    # 3. ALL 范围：可查询/过滤/导出/处理全部四类主体
    await env.set_scope("101", DataScope.ALL)
    async with env.as_admin("101", dept_id="d1"):
        all_access = await ApiAccessLogController.get_api_access_log_page(
            ApiAccessLogPageReqVO(page=1, page_size=50), env.access_service
        )
        assert all_access.data.total == len(subjects)
        client_only = await ApiAccessLogController.get_api_access_log_page(
            ApiAccessLogPageReqVO(page=1, page_size=50, user_type=UserTypeEnum.CLIENT.code),
            env.access_service,
        )
        assert [item.request_url for item in client_only.data.items] == ["/client/101"]

        all_updated = await ApiErrorLogController.update_api_error_log_status(
            ApiErrorLogUpdateStatusReqVO(
                id=str(error_id_by_url["/member/101"]),
                process_status=ApiErrorLogProcessStatusEnum.IGNORE.code,
            ),
            env.error_service,
            env.context,
        )
        assert all_updated.data is True

    # 4. 后台清理工作负载：可跨全部主体类型清理过期日志
    old_time = now - timedelta(days=30)
    async with env.schema.begin() as conn:
        await conn.execute(update(ApiAccessLogDO.__table__).values(create_time=old_time))
        await conn.execute(update(ApiErrorLogDO.__table__).values(create_time=old_time))
    with env.application.execution():
        async with env.workload_scope("infra.log.access.clean"):
            assert await env.access_service.clean_access_log(14, 100) == len(subjects)
        async with env.workload_scope("infra.log.error.clean"):
            assert await env.error_service.clean_error_log(14, 100) == len(subjects)
