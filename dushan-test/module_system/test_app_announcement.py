from __future__ import annotations

import inspect
from contextlib import asynccontextmanager
from datetime import datetime, timedelta, timezone
from types import SimpleNamespace
from unittest.mock import AsyncMock, Mock
from uuid import uuid4

import pytest
import pytest_asyncio
import yaml
from fastapi import FastAPI
from fastapi.routing import APIRoute
from httpx import ASGITransport, AsyncClient
from pydantic import ValidationError

from fixtures.config_factory import ConfigFactory
from framework.common.exception import ServiceException
from framework.common.page import PageResult
from framework.starter_database.model.base import Base
from framework.starter_database.public import SessionProvider
from framework.starter_di.context.application_context import ApplicationContext
from framework.starter_security.public import (
    LoginSession,
    OpaqueToken,
    SecurityContext,
    SecurityErrorCodes,
    SecurityRealm,
)
from framework.starter_web.exception.global_exception_handler import GlobalExceptionHandler
from framework.starter_web.public import RoutePolicy
from module_system.controller.admin.announcement.vo.announcement_page_req_vo import (
    AnnouncementPageReqVO,
)
from module_system.controller.admin.announcement.vo.announcement_resp_vo import AnnouncementRespVO
from module_system.controller.app.announcement.app_announcement_controller import (
    app_announcement_controller,
)
from module_system.controller.app.announcement.vo.app_announcement_page_req_vo import (
    AppAnnouncementPageReqVO,
)
from module_system.dal.dataobject.announcement.announcement_do import AnnouncementDO
from module_system.dal.mapper.announcement.announcement_mapper import AnnouncementMapper
from module_system.definitions.constants.error_code_constants import ErrorCodeConstants
from module_system.definitions.enums.announcement.announcement_category_enum import (
    AnnouncementCategoryEnum,
)
from module_system.definitions.enums.announcement.announcement_status_enum import (
    AnnouncementStatusEnum,
)
from module_system.definitions.enums.announcement.announcement_visible_scope_enum import (
    AnnouncementVisibleScopeEnum,
)
from module_system.service.announcement.announcement_service import AnnouncementService
from module_system.service.announcement.announcement_service_impl import AnnouncementServiceImpl
from server.bootstrap.bootstrap_step_spec import APP_BOOTSTRAP_STEPS
from server.starter_server import StarterServer

pytestmark = pytest.mark.unit


def _member_session(member_id: int = 100) -> LoginSession:
    return LoginSession(
        application_id="dushan-system",
        domain="member",
        token_digest=OpaqueToken.digest(f"announcement-member-{member_id}-" + "b" * 32),
        session_id=f"sess-ann-{member_id}",
        family_id=f"fam-ann-{member_id}",
        account_id=str(member_id),
        realm=SecurityRealm.ACCOUNT,
        expires_at=datetime.now(timezone.utc) + timedelta(hours=1),
        revoked=False,
        account_enabled=True,
        credential_revision=1,
        current_credential_revision=1,
        authorization_revision="1:1",
        scopes=frozenset({"user.read"}),
    )


@pytest_asyncio.fixture(scope="module", loop_scope="module")
async def system_announcement_runtime(tmp_path_factory):
    """使用真实 StarterServer 启动 framework + system 并建立公告 SQLite 表。"""
    tmp_path = tmp_path_factory.mktemp("system-announcement-runtime")
    db_file = (tmp_path / "system_announcement.db").as_posix()
    values = ConfigFactory.values()
    values["modules"]["enabled"] = ["framework", "system"]
    values["server"]["reload"] = False
    values["log"]["enable_file_overall"] = False
    values["log"]["console_level"] = "WARNING"
    models = values["config"]["models"]
    models["database"].update(
        enabled=True,
        health_check_enabled=False,
        id_strategy="snowflake",
        snowflake_machine_id=962,
        sources=[
            dict(
                name="primary",
                url=f"sqlite+aiosqlite:///{db_file}",
                role="primary",
                weight=100,
                pool=None,
                tls=None,
            )
        ],
    )
    models["security"].update(enabled=True, permission_cache_enabled=False, bizlog_enabled=False)
    models["data_permission"].update(enabled=False, cache_enabled=False)
    models["cache"].update(enabled=False)
    models["protection"].update(enabled=False)
    models["ip"].update(enabled=False)
    models["system"].update(
        workload_credential=uuid4().hex + uuid4().hex,
        message_signing_key=uuid4().hex + uuid4().hex,
        sms_callback_token=uuid4().hex + uuid4().hex,
        refresh_cookie_secure=False,
        allowed_origins=["http://testserver"],
    )
    (tmp_path / "application.yaml").write_text(
        yaml.safe_dump(values, allow_unicode=True), encoding="utf-8"
    )
    selected_steps = tuple(
        step
        for step in APP_BOOTSTRAP_STEPS
        if step.name
        in {
            "配置绑定",
            "Loguru 日志",
            "模块定义与国际化",
            "数据库资源",
            "本站安全资源",
            "Web 路由",
        }
    )
    app = StarterServer.create_app(
        base_dir=tmp_path, app_env="dev", environ={}, steps=selected_steps
    )
    announcement_tables = [Base.metadata.tables["system_announcement"]]
    async with app.router.lifespan_context(app):
        application = app.state.application_context
        with application.execution():
            session_provider = application.container.get(SessionProvider)
            entry = session_provider._transactions.registry.acquire(readonly=False)
            try:
                async with entry.engine.begin() as conn:
                    await conn.run_sync(
                        lambda sync_conn: Base.metadata.create_all(
                            sync_conn, tables=announcement_tables
                        )
                    )
            finally:
                entry.release()
            yield app, application


@pytest.mark.asyncio(loop_scope="module")
async def test_real_started_app_mounts_member_announcement_routes_in_member_domain(
    system_announcement_runtime,
):
    """真实启动的应用已挂载 /app-api/system/announcement 两个接口且归属 member 域。"""
    app, _ = system_announcement_runtime
    routes = {
        (method, route.path): route.endpoint
        for route in app.routes
        if isinstance(route, APIRoute)
        for method in route.methods
    }
    for key in (
        ("GET", "/app-api/system/announcement/page"),
        ("GET", "/app-api/system/announcement/get"),
    ):
        assert key in routes, f"缺少已挂载路由: {key}"
        declared = getattr(routes[key], RoutePolicy.ATTRIBUTE)
        assert declared.requires_identity is True
        assert declared.domain == "member"
        assert declared.realm == SecurityRealm.ACCOUNT
        assert declared.permissions == ()
        assert declared.roles == ()

    async with AsyncClient(
        transport=ASGITransport(app=app), base_url="http://testserver"
    ) as client:
        response = await client.get("/app-api/system/announcement/page")
        assert response.status_code == 200
        assert response.json()["code"] == SecurityErrorCodes.MISSING.code


def test_announcement_page_and_resp_vo_support_visible_scope():
    """管理端公告分页与响应 VO 支持 visibleScope 校验与序列化。"""
    for scope in (0, 1, 2):
        page_vo = AnnouncementPageReqVO.model_validate({"visibleScope": scope})
        assert page_vo.visible_scope == scope
    with pytest.raises(ValidationError):
        AnnouncementPageReqVO.model_validate({"visibleScope": 9})

    with pytest.raises(ValidationError):
        AppAnnouncementPageReqVO.model_validate({"category": 99})

    resp = AnnouncementRespVO.model_validate(
        AnnouncementDO(
            id=5001,
            title="全员公告",
            content="<p>内容</p>",
            status=AnnouncementStatusEnum.PUBLISHED.code,
            is_top=True,
            sort=1,
            category=AnnouncementCategoryEnum.SYSTEM_MAINTENANCE.code,
            visible_scope=AnnouncementVisibleScopeEnum.ALL.code,
            publisher="运营",
            create_time=datetime(2026, 12, 11, 8, 0, 0),
        )
    )
    assert resp.to_response()["visibleScope"] == AnnouncementVisibleScopeEnum.ALL.code


@pytest.mark.parametrize(
    ("visible_scope", "should_notify_admin"),
    [
        (AnnouncementVisibleScopeEnum.ALL.code, True),
        (AnnouncementVisibleScopeEnum.ADMIN.code, True),
        (AnnouncementVisibleScopeEnum.MEMBER.code, False),
    ],
)
async def test_publish_announcement_notifies_admin_only_when_scope_includes_admin(
    monkeypatch, visible_scope, should_notify_admin
):
    """D1：仅当可见范围含管理员（0 或 2）时才给管理员发站内信，仅会员不发。"""

    @asynccontextmanager
    async def transaction(**_options):
        yield

    monkeypatch.setattr(
        ApplicationContext, "lookup", Mock(return_value=SimpleNamespace(transaction=transaction))
    )
    announcement = AnnouncementDO(
        id=6001,
        title="测试公告",
        content="<p>正文</p>",
        status=AnnouncementStatusEnum.DRAFT.code,
        visible_scope=visible_scope,
    )
    service = AnnouncementServiceImpl()
    service.announcement_mapper = SimpleNamespace(
        select_for_update=AsyncMock(return_value=announcement),
        update_by_id=AsyncMock(),
    )
    service._publish_announcement_notice = AsyncMock()

    published = await service.publish_announcement(6001)

    assert published is True
    assert announcement.status == AnnouncementStatusEnum.PUBLISHED.code
    service.announcement_mapper.update_by_id.assert_awaited_once_with(announcement)
    if should_notify_admin:
        service._publish_announcement_notice.assert_awaited_once_with(announcement)
    else:
        service._publish_announcement_notice.assert_not_awaited()


@pytest.mark.asyncio(loop_scope="module")
async def test_member_announcement_t4_visibility_filtering_and_admin_scope_query(
    system_announcement_runtime,
):
    """T4：会员端仅返回已发布、未过期、可见范围含会员的公告；其余 get 均返 1002008010。"""
    _, application = system_announcement_runtime
    container = application.container
    mapper = container.get(AnnouncementMapper)
    security_context = container.get(SecurityContext)
    now = datetime.now(timezone.utc).replace(tzinfo=None)

    with application.execution():
        session = _member_session(100)
        with security_context._scope():
            security_context._install(session)
            ann_all = await mapper.insert(
                AnnouncementDO(
                    id=7001,
                    title="全员维护公告",
                    content="<p>全员可见</p>",
                    status=AnnouncementStatusEnum.PUBLISHED.code,
                    is_top=False,
                    sort=2,
                    category=AnnouncementCategoryEnum.SYSTEM_MAINTENANCE.code,
                    visible_scope=AnnouncementVisibleScopeEnum.ALL.code,
                    publish_time=now - timedelta(hours=1),
                    expire_time=now + timedelta(days=1),
                    publisher="管理员",
                )
            )
            ann_member = await mapper.insert(
                AnnouncementDO(
                    id=7002,
                    title="会员专属权益公告",
                    content="<p>仅会员可见</p>",
                    status=AnnouncementStatusEnum.PUBLISHED.code,
                    is_top=True,
                    sort=5,
                    category=AnnouncementCategoryEnum.FEATURE_RELEASE.code,
                    visible_scope=AnnouncementVisibleScopeEnum.MEMBER.code,
                    publish_time=now - timedelta(hours=1),
                    expire_time=None,
                    publisher="运营",
                )
            )
            ann_admin = await mapper.insert(
                AnnouncementDO(
                    id=7003,
                    title="后台内部公告",
                    content="<p>仅管理员可见</p>",
                    status=AnnouncementStatusEnum.PUBLISHED.code,
                    is_top=True,
                    sort=0,
                    category=AnnouncementCategoryEnum.SYSTEM_MAINTENANCE.code,
                    visible_scope=AnnouncementVisibleScopeEnum.ADMIN.code,
                    publish_time=now - timedelta(hours=1),
                    expire_time=now + timedelta(days=1),
                    publisher="管理员",
                )
            )
            ann_draft = await mapper.insert(
                AnnouncementDO(
                    id=7004,
                    title="全员草稿公告",
                    content="<p>草稿</p>",
                    status=AnnouncementStatusEnum.DRAFT.code,
                    is_top=False,
                    sort=1,
                    category=AnnouncementCategoryEnum.SYSTEM_MAINTENANCE.code,
                    visible_scope=AnnouncementVisibleScopeEnum.ALL.code,
                    publish_time=None,
                    expire_time=now + timedelta(days=1),
                    publisher="管理员",
                )
            )
            ann_expired = await mapper.insert(
                AnnouncementDO(
                    id=7005,
                    title="已过期全员公告",
                    content="<p>已过期</p>",
                    status=AnnouncementStatusEnum.PUBLISHED.code,
                    is_top=False,
                    sort=1,
                    category=AnnouncementCategoryEnum.SYSTEM_MAINTENANCE.code,
                    visible_scope=AnnouncementVisibleScopeEnum.ALL.code,
                    publish_time=now - timedelta(days=2),
                    expire_time=now - timedelta(seconds=1),
                    publisher="管理员",
                )
            )

            # 管理端分页按 visible_scope=0（含 falsy 0）精准筛选
            admin_all_scope_page = await mapper.select_page(
                AnnouncementPageReqVO(visible_scope=AnnouncementVisibleScopeEnum.ALL.code)
            )
            assert {item.id for item in admin_all_scope_page.items} == {
                ann_all.id,
                ann_draft.id,
                ann_expired.id,
            }
            admin_member_scope_page = await mapper.select_page(
                AnnouncementPageReqVO(visible_scope=AnnouncementVisibleScopeEnum.MEMBER.code)
            )
            assert [item.id for item in admin_member_scope_page.items] == [ann_member.id]

    test_app = FastAPI()
    test_app.state.application_context = application
    GlobalExceptionHandler().register(test_app)
    test_app.include_router(app_announcement_controller, prefix="/app-api/system")

    @test_app.middleware("http")
    async def bind_context(request, call_next):
        session = _member_session(100)
        with application.execution():
            with security_context._scope():
                security_context._install(session)
                return await call_next(request)

    async with AsyncClient(
        transport=ASGITransport(app=test_app), base_url="http://testserver"
    ) as client:
        # 会员端分页仅返回前 2 条，且置顶的会员专属公告排在前面
        page_body = (await client.get("/app-api/system/announcement/page")).json()
        assert page_body["code"] == 0, page_body
        assert page_body["data"]["total"] == 2
        assert [item["id"] for item in page_body["data"]["items"]] == [
            str(ann_member.id),
            str(ann_all.id),
        ]

        # 标题与类别筛选
        filtered = (
            await client.get(
                "/app-api/system/announcement/page",
                params={
                    "title": "维护",
                    "category": str(AnnouncementCategoryEnum.SYSTEM_MAINTENANCE.code),
                },
            )
        ).json()
        assert filtered["code"] == 0
        assert [item["id"] for item in filtered["data"]["items"]] == [str(ann_all.id)]

        # 前 2 条 get 成功
        for visible_id in (ann_all.id, ann_member.id):
            detail = (
                await client.get("/app-api/system/announcement/get", params={"id": str(visible_id)})
            ).json()
            assert detail["code"] == 0, detail
            assert detail["data"]["id"] == str(visible_id)
            assert "visibleScope" not in detail["data"]

        # 后 3 条（仅管理员、草稿、已过期）与不存在 ID 一律抛 ANNOUNCEMENT_NOT_FOUND
        for hidden_id in (ann_admin.id, ann_draft.id, ann_expired.id, 999999):
            detail = (
                await client.get("/app-api/system/announcement/get", params={"id": str(hidden_id)})
            ).json()
            assert detail["code"] == ErrorCodeConstants.ANNOUNCEMENT_NOT_FOUND.code, hidden_id


async def test_member_announcement_service_uses_utc_now_without_test_now_param():
    """会员公告查询方法不暴露测试用 now 参数或 _utc_naive_now，直接取 UTC 当前时间。"""
    assert list(inspect.signature(AnnouncementService.get_member_announcement_page).parameters) == [
        "self",
        "page_req_vo",
    ]
    assert list(
        inspect.signature(AnnouncementServiceImpl.get_member_announcement_page).parameters
    ) == ["self", "page_req_vo"]
    assert list(inspect.signature(AnnouncementService.get_member_announcement).parameters) == [
        "self",
        "id",
    ]
    assert list(inspect.signature(AnnouncementServiceImpl.get_member_announcement).parameters) == [
        "self",
        "id",
    ]
    assert not hasattr(AnnouncementServiceImpl, "_utc_naive_now")

    expected_page = PageResult(items=[], total=0)
    expected_item = AnnouncementDO(id=8001, title="有效公告")
    service = AnnouncementServiceImpl()
    service.announcement_mapper = SimpleNamespace(
        select_member_page=AsyncMock(return_value=expected_page),
        select_member_by_id=AsyncMock(side_effect=[expected_item, None]),
    )
    req_vo = AppAnnouncementPageReqVO()

    with pytest.raises(TypeError):
        await service.get_member_announcement_page(req_vo, now=datetime(2026, 12, 11, 0, 0, 0))
    with pytest.raises(TypeError):
        await service.get_member_announcement(8001, now=datetime(2026, 12, 11, 0, 0, 0))

    before_page = datetime.now(timezone.utc).replace(tzinfo=None)
    page = await service.get_member_announcement_page(req_vo)
    after_page = datetime.now(timezone.utc).replace(tzinfo=None)
    assert page is expected_page
    passed_req, page_now = service.announcement_mapper.select_member_page.await_args.args
    assert passed_req is req_vo
    assert page_now.tzinfo is None
    assert before_page <= page_now <= after_page

    before_get = datetime.now(timezone.utc).replace(tzinfo=None)
    found = await service.get_member_announcement(8001)
    after_get = datetime.now(timezone.utc).replace(tzinfo=None)
    assert found is expected_item
    passed_id, get_now = service.announcement_mapper.select_member_by_id.await_args_list[0].args
    assert passed_id == 8001
    assert get_now.tzinfo is None
    assert before_get <= get_now <= after_get

    with pytest.raises(ServiceException) as exc_info:
        await service.get_member_announcement(8002)
    assert exc_info.value.error_code == ErrorCodeConstants.ANNOUNCEMENT_NOT_FOUND
