from __future__ import annotations

from datetime import datetime, timedelta, timezone
from uuid import uuid4

import pytest
import pytest_asyncio
import yaml
from fastapi import FastAPI
from httpx import ASGITransport, AsyncClient
from pydantic import ValidationError

from fixtures.config_factory import ConfigFactory
from framework.common.enums import UserTypeEnum
from framework.starter_database.model.base import Base
from framework.starter_database.public import SessionProvider
from framework.starter_security.public import (
    LoginSession,
    OpaqueToken,
    SecurityContext,
    SecurityRealm,
)
from framework.starter_web.exception.global_exception_handler import GlobalExceptionHandler
from module_system.controller.admin.notification.notice_message_controller import (
    notice_message_controller,
)
from module_system.controller.admin.notification.vo.notice_message.notice_message_my_page_req_vo import (
    NoticeMessageMyPageReqVO,
)
from module_system.dal.dataobject.notification.notice_message_do import NoticeMessageDO
from module_system.dal.mapper.notification.notice_message_mapper import NoticeMessageMapper
from module_system.definitions.enums.notification.notice_type_enum import NoticeTypeEnum
from module_system.definitions.enums.notification.notification_channel_enum import (
    NotificationChannelEnum,
)
from server.bootstrap.bootstrap_step_spec import APP_BOOTSTRAP_STEPS
from server.starter_server import StarterServer

pytestmark = pytest.mark.unit


def _admin_session(admin_id: int) -> LoginSession:
    return LoginSession(
        application_id="dushan-system",
        domain="admin",
        token_digest=OpaqueToken.digest(f"admin-token-{admin_id}-" + "a" * 32),
        session_id=f"admin-sess-{admin_id}",
        family_id=f"admin-fam-{admin_id}",
        account_id=str(admin_id),
        realm=SecurityRealm.ACCOUNT,
        expires_at=datetime.now(timezone.utc) + timedelta(hours=1),
        revoked=False,
        account_enabled=True,
        credential_revision=1,
        current_credential_revision=1,
        authorization_revision="1:1",
        scopes=frozenset({"user.read"}),
    )


def _make_message(
    *,
    message_id: int,
    user_id: int,
    user_type: int,
    notice_title: str,
    notice_type: int,
) -> NoticeMessageDO:
    return NoticeMessageDO(
        id=message_id,
        user_id=user_id,
        user_type=user_type,
        notice_id=7000 + message_id,
        notice_title=notice_title,
        notice_content="<p>消息正文</p>",
        notice_type=notice_type,
        publisher_info=None,
        sent_channels=[NotificationChannelEnum.INTERNAL.code],
        read_status=False,
        read_time=None,
        create_time=datetime(2026, 12, 11, 10, 0, 0),
    )


@pytest_asyncio.fixture(scope="module", loop_scope="module")
async def admin_inbox_runtime(tmp_path_factory):
    """启动 framework + system 并在 SQLite 建立站内信表，用于管理端我的站内信筛选验证。"""
    tmp_path = tmp_path_factory.mktemp("admin-inbox-runtime")
    db_file = (tmp_path / "admin_inbox.db").as_posix()
    values = ConfigFactory.values()
    values["modules"]["enabled"] = ["framework", "system"]
    values["server"]["reload"] = False
    values["log"]["enable_file_overall"] = False
    values["log"]["console_level"] = "WARNING"
    values["banner"]["enabled"] = False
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


def test_admin_notice_message_my_page_req_vo_uses_int_and_validates_enum():
    """管理端我的站内信分页 VO 将 notice_type 解析为整数并按 NoticeTypeEnum 严格校验。"""
    assert NoticeMessageMyPageReqVO().notice_type is None

    for member in NoticeTypeEnum:
        from_int = NoticeMessageMyPageReqVO.model_validate({"noticeType": member.code})
        assert type(from_int.notice_type) is int
        assert from_int.notice_type == member.code

        from_query_str = NoticeMessageMyPageReqVO.model_validate({"noticeType": str(member.code)})
        assert type(from_query_str.notice_type) is int
        assert from_query_str.notice_type == member.code

    for invalid_value in (0, -1, 999, "0", "999", "not-an-int", "true", "false", "1.5"):
        with pytest.raises(ValidationError):
            NoticeMessageMyPageReqVO.model_validate({"noticeType": invalid_value})


async def test_select_page_my_binds_integer_notice_type_matching_column():
    """核对 NoticeMessageMapper.select_page_my 传给 Integer 列的查询参数类型为 int。"""
    from unittest.mock import AsyncMock

    from framework.common.page import PageResult

    assert NoticeMessageDO.__table__.c.notice_type.type.python_type is int
    mapper = NoticeMessageMapper()
    mapper.paginate_query = AsyncMock(return_value=PageResult(items=[], total=0))
    req_vo = NoticeMessageMyPageReqVO.model_validate({"noticeType": "2"})

    await mapper.select_page_my(req_vo, 101, UserTypeEnum.ADMIN.code)

    stmt = mapper.paginate_query.await_args.args[0]
    compiled = stmt.compile()
    assert type(compiled.params["notice_type_1"]) is int
    assert compiled.params["notice_type_1"] == NoticeTypeEnum.USER.code


@pytest.mark.asyncio(loop_scope="module")
async def test_admin_my_notice_message_page_filters_by_notice_type_and_rejects_invalid(
    admin_inbox_runtime,
):
    """管理端我的站内信按整数 noticeType 准确筛选对应消息，非法类型值返回 422 参数错误。"""
    _, application = admin_inbox_runtime
    container = application.container
    mapper = container.get(NoticeMessageMapper)
    security_context = container.get(SecurityContext)

    with application.execution():
        session = _admin_session(101)
        with security_context._scope():
            security_context._install(session)
            await mapper.insert(
                _make_message(
                    message_id=4001,
                    user_id=101,
                    user_type=UserTypeEnum.ADMIN.code,
                    notice_title="系统通知甲",
                    notice_type=NoticeTypeEnum.SYSTEM.code,
                )
            )
            await mapper.insert(
                _make_message(
                    message_id=4002,
                    user_id=101,
                    user_type=UserTypeEnum.ADMIN.code,
                    notice_title="系统通知乙",
                    notice_type=NoticeTypeEnum.SYSTEM.code,
                )
            )
            await mapper.insert(
                _make_message(
                    message_id=4003,
                    user_id=101,
                    user_type=UserTypeEnum.ADMIN.code,
                    notice_title="用户通知甲",
                    notice_type=NoticeTypeEnum.USER.code,
                )
            )
            await mapper.insert(
                _make_message(
                    message_id=4004,
                    user_id=101,
                    user_type=UserTypeEnum.MEMBER.code,
                    notice_title="同号会员系统通知",
                    notice_type=NoticeTypeEnum.SYSTEM.code,
                )
            )
            await mapper.insert(
                _make_message(
                    message_id=4005,
                    user_id=202,
                    user_type=UserTypeEnum.ADMIN.code,
                    notice_title="他人管理员系统通知",
                    notice_type=NoticeTypeEnum.SYSTEM.code,
                )
            )

    test_app = FastAPI()
    test_app.state.application_context = application
    GlobalExceptionHandler().register(test_app)
    test_app.include_router(notice_message_controller, prefix="/admin-api/system")

    @test_app.middleware("http")
    async def bind_context(request, call_next):
        session = _admin_session(101)
        with application.execution():
            with security_context._scope():
                security_context._install(session)
                return await call_next(request)

    async with AsyncClient(
        transport=ASGITransport(app=test_app), base_url="http://testserver"
    ) as client:
        # 按系统通知（1）筛选：只返回当前管理员的 4002、4001
        sys_resp = await client.get(
            "/admin-api/system/notification/message/my-page",
            params={"noticeType": str(NoticeTypeEnum.SYSTEM.code)},
        )
        assert sys_resp.status_code == 200
        sys_body = sys_resp.json()
        assert sys_body["code"] == 0, sys_body
        assert sys_body["data"]["total"] == 2
        assert [item["id"] for item in sys_body["data"]["items"]] == ["4002", "4001"]
        assert all(
            item["noticeType"] == NoticeTypeEnum.SYSTEM.code for item in sys_body["data"]["items"]
        )

        # 按用户通知（2）筛选：只返回 4003
        user_resp = await client.get(
            "/admin-api/system/notification/message/my-page",
            params={"noticeType": str(NoticeTypeEnum.USER.code)},
        )
        assert user_resp.status_code == 200
        user_body = user_resp.json()
        assert user_body["code"] == 0, user_body
        assert user_body["data"]["total"] == 1
        assert [item["id"] for item in user_body["data"]["items"]] == ["4003"]

        # 按警告通知（5）筛选：无匹配消息
        empty_resp = await client.get(
            "/admin-api/system/notification/message/my-page",
            params={"noticeType": str(NoticeTypeEnum.ALERT.code)},
        )
        assert empty_resp.status_code == 200
        assert empty_resp.json()["code"] == 0
        assert empty_resp.json()["data"]["total"] == 0

        # 非法枚举值与非整数值返回 422 参数错误
        for bad_type in ("999", "0", "abc", "true"):
            bad_resp = await client.get(
                "/admin-api/system/notification/message/my-page",
                params={"noticeType": bad_type},
            )
            assert bad_resp.status_code == 200
            bad_body = bad_resp.json()
            assert bad_body["code"] == 422, (bad_type, bad_body)
