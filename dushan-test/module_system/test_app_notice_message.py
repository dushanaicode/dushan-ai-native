from __future__ import annotations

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

from fixtures.config_factory import ConfigFactory
from framework.common.enums import StatusEnum, UserTypeEnum
from framework.common.exception import GlobalErrorCodeConstants, ServiceException
from framework.common.page import PageResult
from framework.common.schemas.request import IdListReqVO, IdReqVO
from framework.starter_database.model.base import Base
from framework.starter_database.public import SessionProvider
from framework.starter_di.public import ApplicationContext
from framework.starter_security.public import (
    LoginSession,
    OpaqueToken,
    SecurityContext,
    SecurityErrorCodes,
    SecurityRealm,
)
from framework.starter_web.exception.global_exception_handler import GlobalExceptionHandler
from framework.starter_web.public import AccessLogPolicy, RoutePolicy
from module_system.api.user.dto.admin_user_resp_dto import AdminUserRespDTO
from module_system.controller.admin.notification.notice_log_controller import NoticeLogController
from module_system.controller.admin.notification.vo.notice.notice_send_req_vo import (
    NoticeSendReqVO,
)
from module_system.controller.admin.notification.vo.notice.notice_send_resp_vo import (
    NoticeSendRespVO,
)
from module_system.controller.admin.notification.vo.notice_message.notice_message_my_page_req_vo import (
    NoticeMessageMyPageReqVO,
)
from module_system.controller.app.notification.app_notice_message_controller import (
    AppNoticeMessageController,
    app_notice_message_controller,
)
from module_system.controller.app.notification.vo.app_notice_message_my_page_req_vo import (
    AppNoticeMessageMyPageReqVO,
)
from module_system.controller.app.notification.vo.app_notice_publisher_info_vo import (
    AppNoticePublisherInfoVO,
)
from module_system.dal.dataobject.notification.notice_do import NoticeDO
from module_system.dal.dataobject.notification.notice_log_do import NoticeLogDO
from module_system.dal.dataobject.notification.notice_message_do import NoticeMessageDO
from module_system.dal.dataobject.user.admin_user_do import AdminUserDO
from module_system.dal.mapper.notification.notice_message_mapper import NoticeMessageMapper
from module_system.definitions.constants.error_code_constants import ErrorCodeConstants
from module_system.definitions.enums.notification.notice_push_target_type_enum import (
    NoticePushTargetTypeEnum,
)
from module_system.definitions.enums.notification.notice_type_enum import NoticeTypeEnum
from module_system.definitions.enums.notification.notification_channel_enum import (
    NotificationChannelEnum,
)
from module_system.framework.notification.channel.internal_notification_handler import (
    InternalNotificationHandler,
)
from module_system.framework.notification.channel.mail_notification_handler import (
    MailNotificationHandler,
)
from module_system.framework.notification.channel.sms_notification_handler import (
    SmsNotificationHandler,
)
from module_system.framework.notification.model.notification_dispatch_result import (
    NotificationDispatchResult,
)
from module_system.framework.notification.model.notification_recipient import NotificationRecipient
from module_system.service.notification.notice_message_service import NoticeMessageService
from module_system.service.notification.notice_message_service_impl import (
    NoticeMessageServiceImpl,
)
from module_system.service.notification.notice_service_impl import NoticeServiceImpl
from module_system.spi.member.dto.member_recipient_dto import MemberRecipientDTO
from module_system.spi.member.member_recipient_provider import MemberRecipientProvider
from server.bootstrap.bootstrap_step_spec import APP_BOOTSTRAP_STEPS
from server.starter_server import StarterServer

pytestmark = pytest.mark.unit


def _member_session(member_id: int) -> LoginSession:
    return LoginSession(
        application_id="dushan-system",
        domain="member",
        token_digest=OpaqueToken.digest(f"member-token-{member_id}-" + "a" * 32),
        session_id=f"sess-{member_id}",
        family_id=f"fam-{member_id}",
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


def _sample_message(
    *,
    message_id: int = 1001,
    user_id: int = 100,
    user_type: int = UserTypeEnum.MEMBER.code,
    notice_id: int = 5001,
    notice_title: str = "会员活动通知",
    notice_content: str = "<p>活动详情</p>",
    notice_type: int = NoticeTypeEnum.SYSTEM.code,
    read_status: bool = False,
    read_time: datetime | None = None,
    publisher_info: dict | None = None,
) -> NoticeMessageDO:
    return NoticeMessageDO(
        id=message_id,
        user_id=user_id,
        user_type=user_type,
        notice_id=notice_id,
        notice_title=notice_title,
        notice_content=notice_content,
        notice_type=notice_type,
        publisher_info=publisher_info,
        sent_channels=[NotificationChannelEnum.INTERNAL.code],
        read_status=read_status,
        read_time=read_time,
        create_time=datetime(2026, 12, 11, 10, 0, 0),
    )


@pytest_asyncio.fixture(scope="module", loop_scope="module")
async def system_inbox_runtime(tmp_path_factory):
    """使用真实 StarterServer 启动 framework + system 并建立站内信 SQLite 表。"""
    tmp_path = tmp_path_factory.mktemp("system-inbox-runtime")
    db_file = (tmp_path / "system_inbox.db").as_posix()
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
        snowflake_machine_id=961,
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
    inbox_tables = [Base.metadata.tables["system_notification_message"]]
    async with app.router.lifespan_context(app):
        application = app.state.application_context
        with application.execution():
            session_provider = application.container.get(SessionProvider)
            entry = session_provider._transactions.registry.acquire(readonly=False)
            try:
                async with entry.engine.begin() as conn:
                    await conn.run_sync(
                        lambda sync_conn: Base.metadata.create_all(sync_conn, tables=inbox_tables)
                    )
            finally:
                entry.release()
            yield app, application


@pytest.mark.asyncio(loop_scope="module")
async def test_real_started_app_mounts_member_inbox_routes_in_member_domain(system_inbox_runtime):
    """真实启动的应用已挂载 /app-api/system/notification/message 五个接口且归属 member 域。"""
    app, _ = system_inbox_runtime
    routes = {
        (method, route.path): route.endpoint
        for route in app.routes
        if isinstance(route, APIRoute)
        for method in route.methods
    }
    expected = [
        ("GET", "/app-api/system/notification/message/my-page"),
        ("GET", "/app-api/system/notification/message/get"),
        ("GET", "/app-api/system/notification/message/get-unread-count"),
        ("PUT", "/app-api/system/notification/message/update-read"),
        ("PUT", "/app-api/system/notification/message/update-all-read"),
    ]
    for key in expected:
        assert key in routes, f"缺少已挂载路由: {key}"
        declared = getattr(routes[key], RoutePolicy.ATTRIBUTE)
        assert declared.requires_identity is True
        assert declared.domain == "member"
        assert declared.realm == SecurityRealm.ACCOUNT
        assert declared.permissions == ()
        assert declared.roles == ()

    unread_log_policy = getattr(
        routes[("GET", "/app-api/system/notification/message/get-unread-count")],
        AccessLogPolicy.ATTRIBUTE,
    )
    assert unread_log_policy.enabled is False

    async with AsyncClient(
        transport=ASGITransport(app=app), base_url="http://testserver"
    ) as client:
        response = await client.get("/app-api/system/notification/message/my-page")
        assert response.status_code == 200
        assert response.json()["code"] == SecurityErrorCodes.MISSING.code


def test_app_notice_publisher_info_only_exposes_nickname_and_avatar():
    """会员端发布人 VO 仅暴露 nickname 与 avatar，不包含管理员 id/username/deptId。"""
    assert set(AppNoticePublisherInfoVO.model_fields) == {"nickname", "avatar"}
    raw_publisher = {
        "id": 1001,
        "username": "admin_secret",
        "nickname": "渡山客服",
        "avatar": "/avatar.png",
        "dept_id": "2001",
    }
    msg = _sample_message(publisher_info=raw_publisher)
    vo = AppNoticeMessageController._to_resp_vo(msg)
    payload = vo.to_response()
    assert payload["publisherInfo"] == {"nickname": "渡山客服", "avatar": "/avatar.png"}
    assert "id" not in payload["publisherInfo"]
    assert "username" not in payload["publisherInfo"]
    assert "deptId" not in payload["publisherInfo"]


async def test_app_notice_message_get_not_found_raises_error_code():
    """单条站内信查不到或不属于本人时，一律抛 NOTICE_MESSAGE_NOT_FOUND。"""
    service = SimpleNamespace(get_my_notice_message=AsyncMock(return_value=None))
    security = SimpleNamespace(require=lambda: SimpleNamespace(account_id="100"))

    with pytest.raises(ServiceException) as exc_info:
        await AppNoticeMessageController.get_my_notice_message(IdReqVO(id="999"), service, security)

    assert exc_info.value.error_code == ErrorCodeConstants.NOTICE_MESSAGE_NOT_FOUND
    service.get_my_notice_message.assert_awaited_once_with(999, 100, UserTypeEnum.MEMBER.code)


async def test_app_notice_message_endpoints_bind_session_user_and_member_type():
    """5 个会员站内信接口均从会话取用户 ID 且固定传递 MEMBER 用户类型。"""
    msg = _sample_message(
        message_id=2001,
        user_id=100,
        publisher_info={"id": 1, "username": "admin", "nickname": "运营", "avatar": "/a.png"},
    )
    service = SimpleNamespace(
        get_my_notice_message_page=AsyncMock(return_value=PageResult(items=[msg], total=1)),
        get_my_notice_message=AsyncMock(return_value=msg),
        get_unread_notice_message_count=AsyncMock(return_value=3),
        update_notice_message_read=AsyncMock(return_value=1),
        update_all_notice_message_read=AsyncMock(return_value=3),
    )
    security = SimpleNamespace(require=lambda: SimpleNamespace(account_id="100"))

    page_req = AppNoticeMessageMyPageReqVO(
        read_status=False, notice_title="活动", notice_type=NoticeTypeEnum.SYSTEM.code
    )
    page_res = await AppNoticeMessageController.get_my_notice_message_page(
        page_req, service, security
    )
    assert page_res.data.total == 1
    assert page_res.data.items[0].publisher_info.to_response() == {
        "nickname": "运营",
        "avatar": "/a.png",
    }
    service.get_my_notice_message_page.assert_awaited_once_with(
        page_req, 100, UserTypeEnum.MEMBER.code
    )

    detail_res = await AppNoticeMessageController.get_my_notice_message(
        IdReqVO(id="2001"), service, security
    )
    assert detail_res.data.id == "2001"
    service.get_my_notice_message.assert_awaited_once_with(2001, 100, UserTypeEnum.MEMBER.code)

    count_res = await AppNoticeMessageController.get_unread_notice_message_count(service, security)
    assert count_res.data == 3
    service.get_unread_notice_message_count.assert_awaited_once_with(100, UserTypeEnum.MEMBER.code)

    read_res = await AppNoticeMessageController.update_notice_message_read(
        IdListReqVO(ids=["2001"]), service, security
    )
    assert read_res.data is True
    service.update_notice_message_read.assert_awaited_once_with(
        [2001], 100, UserTypeEnum.MEMBER.code
    )

    all_read_res = await AppNoticeMessageController.update_all_notice_message_read(
        service, security
    )
    assert all_read_res.data is True
    service.update_all_notice_message_read.assert_awaited_once_with(100, UserTypeEnum.MEMBER.code)


@pytest.mark.asyncio(loop_scope="module")
async def test_member_inbox_e2e_isolation_and_read_lifecycle(system_inbox_runtime):
    """T1/T2：会员只能查询和标记自己的会员站内信；他人与同 ID 管理员消息均拒访。"""
    _, application = system_inbox_runtime
    container = application.container
    mapper = container.get(NoticeMessageMapper)
    security_context = container.get(SecurityContext)

    with application.execution():
        session_a = _member_session(100)
        with security_context._scope():
            security_context._install(session_a)
            member_a_msg = await mapper.insert(
                _sample_message(
                    message_id=3001,
                    user_id=100,
                    user_type=UserTypeEnum.MEMBER.code,
                    notice_title="会员 A 专属通知",
                    publisher_info={
                        "id": 9,
                        "username": "root_admin",
                        "nickname": "平台客服",
                        "avatar": "/kf.png",
                        "dept_id": "88",
                    },
                )
            )
            admin_same_id_msg = await mapper.insert(
                _sample_message(
                    message_id=3002,
                    user_id=100,
                    user_type=UserTypeEnum.ADMIN.code,
                    notice_title="同 ID 管理员内部消息",
                )
            )
            member_b_msg = await mapper.insert(
                _sample_message(
                    message_id=3003,
                    user_id=200,
                    user_type=UserTypeEnum.MEMBER.code,
                    notice_title="会员 B 专属通知",
                )
            )

    test_app = FastAPI()
    test_app.state.application_context = application
    GlobalExceptionHandler().register(test_app)
    test_app.include_router(app_notice_message_controller, prefix="/app-api/system")
    active_member_id = {"value": 100}

    @test_app.middleware("http")
    async def bind_context(request, call_next):
        session = _member_session(active_member_id["value"])
        with application.execution():
            with security_context._scope():
                security_context._install(session)
                return await call_next(request)

    async with AsyncClient(
        transport=ASGITransport(app=test_app), base_url="http://testserver"
    ) as client:
        active_member_id["value"] = 100
        page_body = (
            await client.get(
                "/app-api/system/notification/message/my-page",
                params={"readStatus": "false", "noticeType": str(NoticeTypeEnum.SYSTEM.code)},
            )
        ).json()
        assert page_body["code"] == 0, page_body
        assert page_body["data"]["total"] == 1
        assert [item["id"] for item in page_body["data"]["items"]] == [str(member_a_msg.id)]
        assert page_body["data"]["items"][0]["publisherInfo"] == {
            "nickname": "平台客服",
            "avatar": "/kf.png",
        }

        unread_body = (
            await client.get("/app-api/system/notification/message/get-unread-count")
        ).json()
        assert unread_body["code"] == 0
        assert unread_body["data"] == 1

        # T2②：会员 A（id=100）尝试读取同 ID 管理员消息 -> 1002008020
        admin_msg_body = (
            await client.get(
                "/app-api/system/notification/message/get",
                params={"id": str(admin_same_id_msg.id)},
            )
        ).json()
        assert admin_msg_body["code"] == ErrorCodeConstants.NOTICE_MESSAGE_NOT_FOUND.code

        # T2①：会员 B（id=200）尝试读取会员 A 消息 -> 1002008020
        active_member_id["value"] = 200
        other_get_body = (
            await client.get(
                "/app-api/system/notification/message/get",
                params={"id": str(member_a_msg.id)},
            )
        ).json()
        assert other_get_body["code"] == ErrorCodeConstants.NOTICE_MESSAGE_NOT_FOUND.code

        # T2③：会员 B 尝试将会员 A 消息标为已读 -> 静默忽略，会员 A 消息仍未读
        other_read_body = (
            await client.put(
                "/app-api/system/notification/message/update-read",
                json={"ids": [str(member_a_msg.id)]},
            )
        ).json()
        assert other_read_body["code"] == 0

        active_member_id["value"] = 100
        detail_body = (
            await client.get(
                "/app-api/system/notification/message/get",
                params={"id": str(member_a_msg.id)},
            )
        ).json()
        assert detail_body["code"] == 0
        assert detail_body["data"]["readStatus"] is False
        assert detail_body["data"]["publisherInfo"] == {
            "nickname": "平台客服",
            "avatar": "/kf.png",
        }

        # T1：会员 A 标记自己消息已读 -> readStatus=True, readTime 写入, 未读数 1 -> 0
        mark_read_body = (
            await client.put(
                "/app-api/system/notification/message/update-read",
                json={"ids": [str(member_a_msg.id)]},
            )
        ).json()
        assert mark_read_body["code"] == 0

        after_detail = (
            await client.get(
                "/app-api/system/notification/message/get",
                params={"id": str(member_a_msg.id)},
            )
        ).json()
        assert after_detail["data"]["readStatus"] is True
        assert after_detail["data"]["readTime"] is not None

        after_unread = (
            await client.get("/app-api/system/notification/message/get-unread-count")
        ).json()
        assert after_unread["data"] == 0

        # T1：会员 B 全部标记已读
        active_member_id["value"] = 200
        mark_all_body = (
            await client.put("/app-api/system/notification/message/update-all-read")
        ).json()
        assert mark_all_body["code"] == 0
        member_b_unread = (
            await client.get("/app-api/system/notification/message/get-unread-count")
        ).json()
        assert member_b_unread["data"] == 0

        member_b_detail = (
            await client.get(
                "/app-api/system/notification/message/get",
                params={"id": str(member_b_msg.id)},
            )
        ).json()
        assert member_b_detail["data"]["readStatus"] is True
        assert member_b_detail["data"]["readTime"] is not None


def _patch_member_provider(monkeypatch, provider):
    container = SimpleNamespace(
        get_optional=lambda iface: provider if iface is MemberRecipientProvider else None
    )
    monkeypatch.setattr(
        ApplicationContext, "current", classmethod(lambda cls: SimpleNamespace(container=container))
    )


def _member_notice(
    *,
    channels: list[str] | None = None,
    user_type: int = UserTypeEnum.MEMBER.code,
    sms_template_code: str | None = "member_sms_tpl",
    mail_account_id: int | None = 88,
) -> NoticeDO:
    return NoticeDO(
        id=4001,
        title="会员权益升级",
        content="<p>尊享会员升级</p>",
        type=NoticeTypeEnum.SYSTEM.code,
        user_type=user_type,
        channels=[NotificationChannelEnum.INTERNAL.code] if channels is None else channels,
        sms_template_code=sms_template_code,
        mail_account_id=mail_account_id,
        publisher="渡山运营",
        status=StatusEnum.ENABLE.code,
    )


async def test_send_member_notice_resolves_recipients_via_spi_and_skips_disabled(monkeypatch):
    """给会员推送通知经 MemberRecipientProvider 查询收件人，自动跳过禁用会员并返回推送摘要。"""
    members = [
        MemberRecipientDTO(
            id=101,
            username="mem_active",
            nickname="活跃会员",
            mobile="13800138001",
            email="active@example.com",
            status=StatusEnum.ENABLE.code,
        ),
        MemberRecipientDTO(
            id=102,
            username="mem_disabled",
            nickname="停用会员",
            mobile="13800138002",
            email="disabled@example.com",
            status=StatusEnum.DISABLE.code,
        ),
    ]
    provider = SimpleNamespace(get_recipients_by_ids=AsyncMock(return_value=members))
    _patch_member_provider(monkeypatch, provider)

    workload_scopes: list[str] = []

    @asynccontextmanager
    async def _scope(capability: str):
        workload_scopes.append(capability)
        yield

    service = NoticeServiceImpl()
    service.security = SimpleNamespace(current=lambda: SimpleNamespace(account_id="1001"))
    service.workloads = SimpleNamespace(scope=_scope)
    service.notice_mapper = SimpleNamespace(select_by_id=AsyncMock(return_value=_member_notice()))
    service.dept_service = SimpleNamespace()
    service.admin_user_service = SimpleNamespace(
        get_user=AsyncMock(
            return_value=AdminUserDO(
                id=1001, username="admin", nickname="渡山运营", avatar="/op.png", dept_id=2001
            )
        ),
        get_user_info_list_by_ids=AsyncMock(),
    )
    service.notice_log_service = SimpleNamespace(create_notice_log=AsyncMock(return_value=555))
    service.notification_dispatcher = SimpleNamespace(
        validate_channels=lambda channels: list(channels),
        send_notification=AsyncMock(
            return_value=NotificationDispatchResult(
                total_count=2,
                delivered_user_ids={101},
                success_user_ids={101},
                skipped_user_ids={102},
                failed_user_ids=set(),
                skip_reasons=[NoticeServiceImpl.DISABLED_MEMBER_SKIP_REASON],
            )
        ),
    )

    summary = await service.send_notice(NoticeSendReqVO(id="4001", user_ids=["101", "102"]))

    provider.get_recipients_by_ids.assert_awaited_once()
    assert set(provider.get_recipients_by_ids.await_args.args[0]) == {101, 102}
    service.admin_user_service.get_user_info_list_by_ids.assert_not_awaited()
    assert workload_scopes == [NoticeServiceImpl.MEMBER_NOTICE_PUSH_CAPABILITY]
    log_bo = service.notice_log_service.create_notice_log.await_args.args[0]
    assert log_bo.push_target_type == NoticePushTargetTypeEnum.USER.code
    assert log_bo.target_dept_ids is None
    assert log_bo.total_count == 2
    dispatched_users = service.notification_dispatcher.send_notification.await_args.args[1]
    assert [u.id for u in dispatched_users] == [101]
    assert all(isinstance(u, NotificationRecipient) for u in dispatched_users)
    dispatch_context = service.notification_dispatcher.send_notification.await_args.args[2]
    assert dispatch_context.notice_log_id == 555
    assert dispatch_context.skipped_user_ids == {102}
    assert dispatch_context.skip_reasons == [NoticeServiceImpl.DISABLED_MEMBER_SKIP_REASON]
    assert summary == NoticeSendRespVO(
        notice_log_id=555,
        total_count=2,
        success_count=1,
        skipped_count=1,
        fail_count=0,
    )


async def test_send_member_notice_rejects_dept_ids_with_400(monkeypatch):
    """T3：给会员通知传非空 deptIds 时直接返回 400。"""
    _patch_member_provider(monkeypatch, SimpleNamespace(get_recipients_by_ids=AsyncMock()))
    service = NoticeServiceImpl()
    service.notice_mapper = SimpleNamespace(select_by_id=AsyncMock(return_value=_member_notice()))

    with pytest.raises(ServiceException) as exc_info:
        await service.send_notice(NoticeSendReqVO(id="4001", user_ids=["101"], dept_ids=["10"]))

    assert exc_info.value.error_code == GlobalErrorCodeConstants.BAD_REQUEST
    assert "部门" in exc_info.value.msg


async def test_send_member_notice_fails_closed_503_when_member_module_disabled(monkeypatch):
    """T3/2.7：会员模块未启用（无 MemberRecipientProvider）时推送会员通知直接 503 失败。"""
    _patch_member_provider(monkeypatch, None)
    service = NoticeServiceImpl()
    service.notice_mapper = SimpleNamespace(select_by_id=AsyncMock(return_value=_member_notice()))

    with pytest.raises(ServiceException) as exc_info:
        await service.send_notice(NoticeSendReqVO(id="4001", user_ids=["101"]))

    assert exc_info.value.error_code == GlobalErrorCodeConstants.SERVICE_UNAVAILABLE


async def test_internal_channel_skips_admin_websocket_for_member_but_pushes_for_admin():
    """站内信渠道按 user_type 分流：会员不发管理端 WebSocket，管理员照常投递。"""
    recipients = [NotificationRecipient(id=101, nickname="会员A")]
    after_commit = Mock()
    handler = InternalNotificationHandler()
    handler.settings = SimpleNamespace(enabled=True)
    handler.database = SimpleNamespace(after_commit=after_commit)
    handler.websocket = SimpleNamespace(send=AsyncMock())

    member_res = await InternalNotificationHandler.send.__wrapped__(
        handler, _member_notice(user_type=UserTypeEnum.MEMBER.code), recipients, {101: 9001}
    )
    assert member_res.success_user_ids == {101}
    assert after_commit.call_count == 0

    admin_res = await InternalNotificationHandler.send.__wrapped__(
        handler, _member_notice(user_type=UserTypeEnum.ADMIN.code), recipients, {101: 9002}
    )
    assert admin_res.success_user_ids == {101}
    assert after_commit.call_count == 1


async def test_sms_channel_branches_between_member_and_admin():
    """短信渠道在循环前预准备模板与渠道，按 user_type 投递，缺手机号仅记跳过不计失败。"""
    recipients = [
        NotificationRecipient(id=101, mobile="13800138001", nickname="有号用户"),
        NotificationRecipient(id=102, mobile=None, nickname="无号用户"),
    ]
    prepared = SimpleNamespace(template_code="member_sms_tpl")
    sms_service = SimpleNamespace(
        prepare_sms_delivery=AsyncMock(return_value=prepared),
        send_prepared_single_sms=AsyncMock(return_value=1),
    )
    handler = SmsNotificationHandler()
    handler.sms_send_service = sms_service

    member_notice = _member_notice(
        channels=[NotificationChannelEnum.SMS.code], user_type=UserTypeEnum.MEMBER.code
    )
    member_res = await handler.send(member_notice, recipients)
    assert member_res.success_user_ids == {101}
    assert member_res.skipped_user_ids == {102}
    assert member_res.failed_user_ids == set()
    assert member_res.success_count == 1
    assert member_res.skipped_count == 1
    assert member_res.fail_count == 0
    assert member_res.failure_reasons == ["用户手机号为空"]
    sms_service.prepare_sms_delivery.assert_awaited_once_with(
        "member_sms_tpl", {"title": member_notice.title, "content": member_notice.content}
    )
    sms_service.send_prepared_single_sms.assert_awaited_once_with(
        "13800138001", 101, UserTypeEnum.MEMBER.code, prepared
    )

    sms_service.prepare_sms_delivery.reset_mock()
    sms_service.send_prepared_single_sms.reset_mock()
    admin_notice = _member_notice(
        channels=[NotificationChannelEnum.SMS.code], user_type=UserTypeEnum.ADMIN.code
    )
    admin_res = await handler.send(admin_notice, recipients)
    assert admin_res.success_user_ids == {101}
    assert admin_res.skipped_user_ids == {102}
    assert admin_res.failed_user_ids == set()
    assert admin_res.success_count == 1
    assert admin_res.skipped_count == 1
    assert admin_res.fail_count == 0
    assert admin_res.failure_reasons == ["用户手机号为空"]
    sms_service.prepare_sms_delivery.assert_awaited_once_with(
        "member_sms_tpl", {"title": admin_notice.title, "content": admin_notice.content}
    )
    sms_service.send_prepared_single_sms.assert_awaited_once_with(
        "13800138001", 101, UserTypeEnum.ADMIN.code, prepared
    )


async def test_mail_channel_branches_between_member_and_admin():
    """邮件渠道按 user_type 分流：会员预准备后逐人单发，管理员按账号批量发，无邮箱仅记跳过不计失败。"""
    recipients = [
        NotificationRecipient(id=101, email="m1@example.com", nickname="会员1"),
        NotificationRecipient(id=102, email="m2@example.com", nickname="会员2"),
        NotificationRecipient(id=103, email=None, nickname="无邮箱会员"),
    ]
    prepared = SimpleNamespace(account_id=88)
    mail_service = SimpleNamespace(
        prepare_mail_from_account=AsyncMock(return_value=prepared),
        send_prepared_multiple_mail=AsyncMock(return_value=10),
        send_multiple_mail_from_account=AsyncMock(return_value=20),
    )
    handler = MailNotificationHandler()
    handler.mail_send_service = mail_service

    member_notice = _member_notice(
        channels=[NotificationChannelEnum.MAIL.code],
        user_type=UserTypeEnum.MEMBER.code,
        mail_account_id=88,
    )
    member_res = await handler.send(member_notice, recipients)
    assert member_res.success_user_ids == {101, 102}
    assert member_res.skipped_user_ids == {103}
    assert member_res.failed_user_ids == set()
    assert member_res.success_count == 2
    assert member_res.skipped_count == 1
    assert member_res.fail_count == 0
    assert member_res.failure_reasons == ["用户邮箱为空"]
    expected_params = {"title": member_notice.title, "content": member_notice.content}
    mail_service.prepare_mail_from_account.assert_awaited_once_with(
        MailNotificationHandler.NOTICE_MAIL_TEMPLATE_CODE, 88, expected_params
    )
    mail_service.send_multiple_mail_from_account.assert_not_awaited()
    assert mail_service.send_prepared_multiple_mail.await_count == 2
    member_calls = [
        (
            call.args[0].user_id,
            call.args[0].user_type,
            call.args[0].to_mails,
            call.args[0].cc_mails,
            call.args[0].bcc_mails,
            call.args[0].template_code,
            call.args[0].template_params,
            call.args[1],
        )
        for call in mail_service.send_prepared_multiple_mail.await_args_list
    ]
    assert member_calls == [
        (
            101,
            UserTypeEnum.MEMBER.code,
            ["m1@example.com"],
            None,
            None,
            MailNotificationHandler.NOTICE_MAIL_TEMPLATE_CODE,
            expected_params,
            prepared,
        ),
        (
            102,
            UserTypeEnum.MEMBER.code,
            ["m2@example.com"],
            None,
            None,
            MailNotificationHandler.NOTICE_MAIL_TEMPLATE_CODE,
            expected_params,
            prepared,
        ),
    ]

    # 全部会员均无邮箱时跳过发送，不调用发信服务
    mail_service.prepare_mail_from_account.reset_mock()
    mail_service.send_prepared_multiple_mail.reset_mock()
    skipped_res = await handler.send(
        member_notice, [NotificationRecipient(id=103, email=None, nickname="无邮箱会员")]
    )
    assert skipped_res.success_user_ids == set()
    assert skipped_res.failed_user_ids == set()
    assert skipped_res.skipped_user_ids == {103}
    assert skipped_res.skipped_count == 1
    assert skipped_res.fail_count == 0
    assert skipped_res.failure_reasons == ["无有效邮箱地址"]
    mail_service.prepare_mail_from_account.assert_not_awaited()
    mail_service.send_prepared_multiple_mail.assert_not_awaited()

    # 管理员分支同样按通知账号逐人隔离发送，避免暴露收件人列表
    mail_service.prepare_mail_from_account.reset_mock()
    mail_service.send_prepared_multiple_mail.reset_mock()
    mail_service.send_multiple_mail_from_account.reset_mock()
    admin_res = await handler.send(
        _member_notice(
            channels=[NotificationChannelEnum.MAIL.code],
            user_type=UserTypeEnum.ADMIN.code,
            mail_account_id=88,
        ),
        recipients,
    )
    assert admin_res.success_user_ids == {101, 102}
    assert admin_res.skipped_user_ids == {103}
    assert admin_res.failed_user_ids == set()
    assert admin_res.skipped_count == 1
    assert admin_res.fail_count == 0
    mail_service.send_multiple_mail_from_account.assert_not_awaited()
    mail_service.prepare_mail_from_account.assert_awaited_once_with(
        MailNotificationHandler.NOTICE_MAIL_TEMPLATE_CODE, 88, expected_params
    )
    assert mail_service.send_prepared_multiple_mail.await_count == 2
    admin_calls = [
        (
            call.args[0].user_id,
            call.args[0].user_type,
            call.args[0].to_mails,
            call.args[0].cc_mails,
            call.args[0].bcc_mails,
            call.args[0].template_code,
            call.args[0].template_params,
            call.args[1],
        )
        for call in mail_service.send_prepared_multiple_mail.await_args_list
    ]
    assert admin_calls == [
        (
            101,
            UserTypeEnum.ADMIN.code,
            ["m1@example.com"],
            None,
            None,
            MailNotificationHandler.NOTICE_MAIL_TEMPLATE_CODE,
            expected_params,
            prepared,
        ),
        (
            102,
            UserTypeEnum.ADMIN.code,
            ["m2@example.com"],
            None,
            None,
            MailNotificationHandler.NOTICE_MAIL_TEMPLATE_CODE,
            expected_params,
            prepared,
        ),
    ]

    # 会员邮件投递局部失败时，失败会员计入 fail_count，无邮箱跳过单列 skipped_count
    mail_service.prepare_mail_from_account.reset_mock()
    mail_service.send_prepared_multiple_mail = AsyncMock(
        side_effect=[RuntimeError("smtp down"), 11]
    )
    partial_res = await handler.send(member_notice, recipients)
    assert partial_res.failed_user_ids == {101}
    assert partial_res.success_user_ids == {102}
    assert partial_res.skipped_user_ids == {103}
    assert partial_res.success_count == 1
    assert partial_res.skipped_count == 1
    assert partial_res.fail_count == 1
    assert partial_res.unsuccessful_user_ids == {101, 103}
    assert partial_res.failure_reasons == ["邮件 MQ 投递失败", "用户邮箱为空"]
    mail_service.prepare_mail_from_account.assert_awaited_once_with(
        MailNotificationHandler.NOTICE_MAIL_TEMPLATE_CODE, 88, expected_params
    )
    assert [call.args[1] for call in mail_service.send_prepared_multiple_mail.await_args_list] == [
        prepared,
        prepared,
    ]


async def test_notice_log_detail_backfills_admin_and_member_and_handles_disabled_member_module(
    monkeypatch,
):
    """通知日志详情按消息用户类型回填管理员与会员账号/昵称；会员模块未启用时会员侧留空且不串读管理员。"""
    created = datetime(2026, 12, 11, 12, 0, 0)
    notice_log = NoticeLogDO(
        id=8001,
        notice_id=4001,
        notice_title="混合日志",
        notice_type=NoticeTypeEnum.SYSTEM.code,
        push_target_type=NoticePushTargetTypeEnum.USER.code,
        push_channels=[NotificationChannelEnum.INTERNAL.code],
        total_count=2,
        success_count=2,
        fail_count=0,
        partial_fail_count=0,
        skipped_count=0,
        partial_skipped_count=0,
        unknown_count=0,
        final_delivered_count=0,
        push_status=1,
        create_time=created,
    )
    # 故意让管理员和会员使用相同 user_id=100，验证按 user_type 严格隔离
    messages = [
        _sample_message(message_id=8101, user_id=100, user_type=UserTypeEnum.ADMIN.code),
        _sample_message(message_id=8102, user_id=100, user_type=UserTypeEnum.MEMBER.code),
    ]
    log_service = SimpleNamespace(
        get_notice_log=AsyncMock(return_value=notice_log),
        get_notice_log_messages=AsyncMock(return_value=messages),
    )
    user_api = SimpleNamespace(
        get_user_map=AsyncMock(
            return_value={
                100: AdminUserRespDTO(id=100, username="admin_100", nickname="管理员100", status=1)
            }
        )
    )

    # 场景 1：会员模块已启用
    provider = SimpleNamespace(
        get_recipients_by_ids=AsyncMock(
            return_value=[
                MemberRecipientDTO(id=100, username="member_100", nickname="会员100", status=1)
            ]
        )
    )
    _patch_member_provider(monkeypatch, provider)
    res_enabled = await NoticeLogController.get_notice_log_detail(
        IdReqVO(id="8001"), log_service, user_api
    )
    items_enabled = res_enabled.data.to_response()["messages"]
    assert [(m["userType"], m["username"], m["nickname"]) for m in items_enabled] == [
        (UserTypeEnum.ADMIN.code, "admin_100", "管理员100"),
        (UserTypeEnum.MEMBER.code, "member_100", "会员100"),
    ]
    user_api.get_user_map.assert_awaited_once_with([100])
    provider.get_recipients_by_ids.assert_awaited_once_with([100])

    # 场景 2：会员模块未启用 -> 会员一侧 username/nickname 留空，不串读同 ID 管理员
    _patch_member_provider(monkeypatch, None)
    res_disabled = await NoticeLogController.get_notice_log_detail(
        IdReqVO(id="8001"), log_service, user_api
    )
    items_disabled = res_disabled.data.to_response()["messages"]
    assert [(m["userType"], m["username"], m["nickname"]) for m in items_disabled] == [
        (UserTypeEnum.ADMIN.code, "admin_100", "管理员100"),
        (UserTypeEnum.MEMBER.code, None, None),
    ]


async def test_my_notice_message_page_declares_and_accepts_both_admin_and_app_req_vos():
    """站内信我的分页接口与 Mapper 如实声明并接收管理端与会员端两种分页请求 VO。"""
    expected_union = NoticeMessageMyPageReqVO | AppNoticeMessageMyPageReqVO
    for method in (
        NoticeMessageService.get_my_notice_message_page,
        NoticeMessageServiceImpl.get_my_notice_message_page,
        NoticeMessageMapper.select_page_my,
    ):
        resolved = eval(method.__annotations__["req_vo"], method.__globals__)
        assert resolved == expected_union

    mapper = NoticeMessageMapper()
    expected_page = PageResult(items=[], total=0)
    mapper.paginate_query = AsyncMock(return_value=expected_page)
    service = NoticeMessageServiceImpl()
    service.notice_message_mapper = mapper

    app_req = AppNoticeMessageMyPageReqVO.model_validate(
        {
            "readStatus": False,
            "noticeTitle": "会员活动",
            "noticeType": NoticeTypeEnum.SYSTEM.code,
            "createTime": ["2026-12-10T00:00:00Z", "2026-12-11T00:00:00Z"],
        }
    )
    admin_req = NoticeMessageMyPageReqVO.model_validate(
        {
            "readStatus": True,
            "noticeTitle": "管理通知",
            "noticeType": str(NoticeTypeEnum.SYSTEM.code),
            "createTime": ["2026-12-10T00:00:00Z", "2026-12-11T00:00:00Z"],
        }
    )

    assert (
        await service.get_my_notice_message_page(app_req, 101, UserTypeEnum.MEMBER.code)
        is expected_page
    )
    assert (
        await service.get_my_notice_message_page(admin_req, 202, UserTypeEnum.ADMIN.code)
        is expected_page
    )
    assert mapper.paginate_query.await_count == 2
    assert mapper.paginate_query.await_args_list[0].args[1] is app_req
    assert mapper.paginate_query.await_args_list[1].args[1] is admin_req
