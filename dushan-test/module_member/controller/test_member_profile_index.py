from __future__ import annotations

from contextlib import asynccontextmanager
from types import SimpleNamespace

import pytest
from fastapi import APIRouter, FastAPI
from fastapi.routing import APIRoute
from httpx import ASGITransport, AsyncClient

from fixtures.config_factory import ConfigFactory
from framework.common.enums import StatusEnum
from framework.common.exception import GlobalErrorCodeConstants
from framework.common.page import PageSettings
from framework.common.security.request_identity import RequestIdentity
from framework.starter_database.config.database_settings import DatabaseSettings
from framework.starter_database.pagination.sql_paginator import SqlPaginator
from framework.starter_database.session.session_provider import SessionProvider
from framework.starter_di.context.application_context import ApplicationContext
from framework.starter_security.definitions.enums.security_realm import SecurityRealm
from framework.starter_web.exception.global_exception_handler import GlobalExceptionHandler
from framework.starter_web.middleware.request_context_middleware import RequestContextMiddleware
from framework.starter_web.routing.route_policy import RoutePolicy
from framework.starter_web.routing.route_registrar import RouteRegistrar
from framework.starter_web.routing.router_registration import RouterRegistration
from module_member.controller.admin.profile.member_profile_index_controller import (
    member_profile_index_controller,
)
from module_member.dal.dataobject.profile.member_profile_index_do import MemberProfileIndexDO
from module_member.dal.dataobject.segment.member_segment_do import MemberSegmentDO
from module_member.dal.mapper.profile.member_profile_index_mapper import MemberProfileIndexMapper
from module_member.definitions.constants.error_code_constants import ErrorCodeConstants
from module_member.definitions.enums.profile.member_profile_index_category_enum import (
    MemberProfileIndexCategoryEnum,
)
from module_member.definitions.enums.profile.member_profile_index_data_type_enum import (
    MemberProfileIndexDataTypeEnum,
)
from module_member.service.profile.member_profile_index_service import MemberProfileIndexService
from module_member.service.profile.member_profile_index_service_impl import (
    MemberProfileIndexServiceImpl,
)


@asynccontextmanager
async def _profile_app(monkeypatch):
    values = ConfigFactory.values()
    db_settings = DatabaseSettings.model_validate(
        {
            **values["config"]["models"]["database"],
            "enabled": True,
            "health_check_enabled": False,
            "id_strategy": "snowflake",
            "snowflake_machine_id": 922,
            "sources": [
                {
                    "name": "primary",
                    "url": "sqlite+aiosqlite:///:memory:",
                    "role": "primary",
                    "weight": 100,
                    "pool": None,
                    "tls": None,
                }
            ],
        }
    )
    page_settings = PageSettings.model_validate(values["page"])

    database = SessionProvider(db_settings)
    await database.open()

    application = SimpleNamespace()
    execution = SimpleNamespace(application=application, active=True)

    mapper = MemberProfileIndexMapper()
    mapper.session_provider = database
    mapper.paginator = SqlPaginator(page_settings)

    service = MemberProfileIndexServiceImpl()
    service.profile_index_mapper = mapper

    registrations = {
        SessionProvider: database,
        MemberProfileIndexService: service,
    }
    application.get_bean = lambda key: registrations[key]
    application.container = SimpleNamespace(
        get=lambda key: registrations[key],
        get_optional=lambda key: registrations.get(key),
    )
    monkeypatch.setattr(ApplicationContext, "current", lambda: application)
    monkeypatch.setattr(ApplicationContext, "current_execution", lambda: execution)

    async def _provide_identity() -> RequestIdentity:
        return RequestIdentity(
            principal_id="1",
        )

    app = FastAPI()
    app.state.application_context = application
    app.state.web_trusted_proxies = ()
    app.state.web_logging_owner = None
    app.add_middleware(RequestContextMiddleware, access_log_enabled=False)
    GlobalExceptionHandler(debug=False).register(app)
    admin_root = APIRouter(prefix="/admin-api/member")
    admin_root.include_router(member_profile_index_controller)
    registrar = RouteRegistrar(app, access_provider=_provide_identity)
    registrar.include(RouterRegistration(router=admin_root))
    registrar.seal()

    try:
        entry = database._registry.acquire(readonly=False)
        try:
            async with entry.engine.begin() as conn:
                await conn.run_sync(
                    lambda sync_conn: MemberProfileIndexDO.metadata.create_all(
                        sync_conn, tables=[MemberProfileIndexDO.__table__]
                    )
                )
        finally:
            entry.release()

        yield SimpleNamespace(app=app, service=service)
    finally:
        await database.close()


@pytest.mark.unit
def test_profile_enums_and_do_comments_and_constraints():
    """验证画像指标枚举编码、DO 注释完整及 uq_/ix_ 命名规范。"""
    assert [code for code, _ in MemberProfileIndexCategoryEnum.choices()] == [
        "basic",
        "behavior",
        "asset",
        "custom",
    ]
    assert [code for code, _ in MemberProfileIndexDataTypeEnum.choices()] == [
        "string",
        "number",
        "boolean",
        "date",
        "array",
    ]

    for model in (MemberProfileIndexDO, MemberSegmentDO):
        table = model.__table__
        assert table.comment, f"{table.name} 缺少表注释"
        for col in table.columns:
            assert col.comment, f"{table.name}.{col.name} 缺少列注释"
        for idx in table.indexes:
            assert idx.name.startswith("ix_"), idx.name
        for constraint in table.constraints:
            if constraint.name is not None and constraint.__class__.__name__ == "UniqueConstraint":
                assert constraint.name.startswith("uq_"), constraint.name


@pytest.mark.unit
async def test_profile_index_controller_routes_crud_list_and_unique_code(monkeypatch):
    """验证画像指标 6 条接口权限、CRUD、可选 ids 列表、软删重建与有效编码唯一。"""
    async with _profile_app(monkeypatch) as env:
        policies: dict[tuple[str, str], RoutePolicy] = {}
        for route in env.app.routes:
            if not isinstance(route, APIRoute) or not route.path.startswith("/admin-api/member"):
                continue
            policy = getattr(route.endpoint, RoutePolicy.ATTRIBUTE, None)
            assert policy is not None
            for method in route.methods - {"HEAD", "OPTIONS"}:
                policies[(method, route.path)] = policy

        expected = {
            ("POST", "/admin-api/member/profile-index/create"): ("member:profile-index:create",),
            ("PUT", "/admin-api/member/profile-index/update"): ("member:profile-index:update",),
            ("PUT", "/admin-api/member/profile-index/update-status"): (
                "member:profile-index:update",
            ),
            ("DELETE", "/admin-api/member/profile-index/delete"): ("member:profile-index:delete",),
            ("GET", "/admin-api/member/profile-index/get"): ("member:profile-index:query",),
            ("GET", "/admin-api/member/profile-index/list"): ("member:profile-index:query",),
            ("GET", "/admin-api/member/profile-index/page"): ("member:profile-index:query",),
        }
        assert set(policies) == set(expected)
        for key, perms in expected.items():
            assert policies[key] == RoutePolicy(permissions=perms, realm=SecurityRealm.ACCOUNT)

        async with AsyncClient(
            transport=ASGITransport(app=env.app), base_url="http://testserver"
        ) as client:
            # 创建两条指标
            r1 = await client.post(
                "/admin-api/member/profile-index/create",
                json={
                    "code": "point_total",
                    "name": "累计积分",
                    "category": "asset",
                    "dataType": "number",
                    "sourceType": "member_user",
                    "sourceConfig": {"column": "point"},
                    "description": "会员当前积分余额",
                    "status": StatusEnum.ENABLE.code,
                },
            )
            assert r1.status_code == 200
            assert r1.json()["code"] == 0
            id1 = r1.json()["data"]
            assert isinstance(id1, str)

            r2 = await client.post(
                "/admin-api/member/profile-index/create",
                json={
                    "code": "tag_100%_ids",
                    "name": "标签集合",
                    "category": "custom",
                    "dataType": "array",
                    "sourceType": "member_user",
                    "status": StatusEnum.DISABLE.code,
                },
            )
            assert r2.json()["code"] == 0
            id2 = r2.json()["data"]

            # 重码报错 PROFILE_INDEX_CODE_EXISTS
            dup = await client.post(
                "/admin-api/member/profile-index/create",
                json={
                    "code": "point_total",
                    "name": "重复编码",
                    "category": "asset",
                    "dataType": "number",
                    "sourceType": "member_user",
                },
            )
            assert dup.json()["code"] == ErrorCodeConstants.PROFILE_INDEX_CODE_EXISTS.code

            # 查不存在抛 PROFILE_INDEX_NOT_EXISTS（非 data=None）
            missing = await client.get(
                "/admin-api/member/profile-index/get", params={"id": "999999"}
            )
            assert missing.json()["code"] == ErrorCodeConstants.PROFILE_INDEX_NOT_EXISTS.code

            # 可选 ids 列表：省略 ids 返回全部；传入重复键 ids 按编号过滤
            all_list = (await client.get("/admin-api/member/profile-index/list")).json()["data"]
            assert [item["id"] for item in all_list] == [id1, id2]

            filtered_list = (
                await client.get("/admin-api/member/profile-index/list", params=[("ids", id2)])
            ).json()["data"]
            assert [item["id"] for item in filtered_list] == [id2]

            # 更新：显式 null 清空 description 与 sourceConfig
            upd = await client.put(
                "/admin-api/member/profile-index/update",
                json={
                    "id": id1,
                    "code": "point_total",
                    "name": "积分余额",
                    "category": "asset",
                    "dataType": "number",
                    "sourceType": "member_user",
                    "sourceConfig": None,
                    "description": None,
                    "status": StatusEnum.ENABLE.code,
                },
            )
            assert upd.json()["code"] == 0
            detail = (
                await client.get("/admin-api/member/profile-index/get", params={"id": id1})
            ).json()["data"]
            assert detail["name"] == "积分余额"
            assert detail["sourceConfig"] is None
            assert detail["description"] is None

            # 行内仅更新状态：不覆盖其余属性，缺记录返回 PROFILE_INDEX_NOT_EXISTS，非法状态返回 422
            st_off = await client.put(
                "/admin-api/member/profile-index/update-status",
                json={"id": id1, "status": StatusEnum.DISABLE.code},
            )
            assert st_off.status_code == 200 and st_off.json()["data"] is True
            detail_off = (
                await client.get("/admin-api/member/profile-index/get", params={"id": id1})
            ).json()["data"]
            assert detail_off["status"] == StatusEnum.DISABLE.code
            assert detail_off["name"] == "积分余额"

            st_missing = await client.put(
                "/admin-api/member/profile-index/update-status",
                json={"id": "999999", "status": StatusEnum.ENABLE.code},
            )
            assert st_missing.json()["code"] == ErrorCodeConstants.PROFILE_INDEX_NOT_EXISTS.code

            st_bad = await client.put(
                "/admin-api/member/profile-index/update-status",
                json={"id": id1, "status": 9},
            )
            assert st_bad.json()["code"] == GlobalErrorCodeConstants.VALIDATION_ERROR.code

            # 分页：按 category / dataType / code(含 %) / status 筛选
            page_resp = (
                await client.get(
                    "/admin-api/member/profile-index/page",
                    params={
                        "code": "100%",
                        "category": "custom",
                        "dataType": "array",
                        "status": StatusEnum.DISABLE.code,
                    },
                )
            ).json()["data"]
            assert page_resp["total"] == 1
            assert page_resp["items"][0]["id"] == id2

            # 软删除后可复用同一 code
            deleted = await client.delete(
                "/admin-api/member/profile-index/delete", params={"id": id1}
            )
            assert deleted.json()["code"] == 0

            recreated = await client.post(
                "/admin-api/member/profile-index/create",
                json={
                    "code": "point_total",
                    "name": "重建积分指标",
                    "category": "asset",
                    "dataType": "number",
                    "sourceType": "member_user",
                },
            )
            assert recreated.json()["code"] == 0
            assert recreated.json()["data"] != id1

            # 并发唯一冲突在事务外映射为 PROFILE_INDEX_CODE_EXISTS
            from unittest.mock import AsyncMock

            from framework.starter_database.public import DatabaseErrorCodes, DatabaseException

            orig_create_tx = env.service._create_profile_index_tx
            env.service._create_profile_index_tx = AsyncMock(
                side_effect=DatabaseException(
                    DatabaseErrorCodes.UNIQUE_VIOLATION, msg="uq_member_profile_index_code"
                )
            )
            try:
                dup_race = await client.post(
                    "/admin-api/member/profile-index/create",
                    json={
                        "code": "point_total",
                        "name": "并发冲突指标",
                        "category": "asset",
                        "dataType": "number",
                        "sourceType": "member_user",
                    },
                )
                assert dup_race.json()["code"] == ErrorCodeConstants.PROFILE_INDEX_CODE_EXISTS.code
            finally:
                env.service._create_profile_index_tx = orig_create_tx
