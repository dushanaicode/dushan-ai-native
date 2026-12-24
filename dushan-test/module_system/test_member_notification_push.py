from __future__ import annotations

from contextlib import asynccontextmanager, nullcontext
from datetime import UTC, datetime, timedelta
from types import SimpleNamespace
from unittest.mock import AsyncMock, Mock
from uuid import uuid4

import pytest
import pytest_asyncio
import yaml
from fastapi import FastAPI, Request
from httpx import ASGITransport, AsyncClient
from loguru import logger
from pydantic import ValidationError
from sqlalchemy import event, insert, select, update

from fixtures.config_factory import ConfigFactory
from framework.common.enums import (
    ApplicationEnvironmentEnum,
    BuiltinTypeEnum,
    StatusEnum,
    UserTypeEnum,
)
from framework.common.exception import ServiceException
from framework.starter_data_permission.public import DataScope
from framework.starter_database.public import SessionProvider
from framework.starter_di.context.application_context import ApplicationContext
from framework.starter_protection.core.protection_service import ProtectionService
from framework.starter_protection.definitions.constants.protection_error_codes import (
    ProtectionErrorCodes,
)
from framework.starter_protection.exception.protection_exception import ProtectionException
from framework.starter_security.core.opaque_token import OpaqueToken
from framework.starter_security.core.security_service import SecurityService
from framework.starter_security.integration.security_access import SecurityAccess
from framework.starter_security.spi.public_request_context_provider import (
    PublicRequestContextProvider,
)
from framework.starter_security.spi.request_access_provider import RequestAccessProvider
from framework.starter_web.exception.global_exception_handler import GlobalExceptionHandler
from framework.starter_web.middleware.request_context_middleware import RequestContextMiddleware
from framework.starter_web.routing.route_registrar import RouteRegistrar
from framework.starter_web.routing.router_registration import RouterRegistration
from module_member.dal.dataobject.level.member_level_do import MemberLevelDO
from module_member.dal.dataobject.user.member_user_do import MemberUserDO
from module_system.controller.admin.notification.vo.notice.notice_save_req_vo import (
    NoticeSaveReqVO,
)
from module_system.controller.admin.notification.vo.notice.notice_send_req_vo import (
    NoticeSendReqVO,
)
from module_system.dal.cache.oauth2.oauth2_access_token_redis_dao import (
    OAuth2AccessTokenRedisDAO,
)
from module_system.dal.dataobject.dept.dept_do import DeptDO
from module_system.dal.dataobject.mail.mail_account_do import MailAccountDO
from module_system.dal.dataobject.mail.mail_log_do import MailLogDO
from module_system.dal.dataobject.mail.mail_template_do import MailTemplateDO
from module_system.dal.dataobject.notification.notice_do import NoticeDO
from module_system.dal.dataobject.notification.notice_log_do import NoticeLogDO
from module_system.dal.dataobject.notification.notice_message_do import NoticeMessageDO
from module_system.dal.dataobject.oauth2.oauth2_access_token_do import OAuth2AccessTokenDO
from module_system.dal.dataobject.oauth2.oauth2_client_do import OAuth2ClientDO
from module_system.dal.dataobject.oauth2.oauth2_refresh_token_do import OAuth2RefreshTokenDO
from module_system.dal.dataobject.permission.authorization_revision_do import (
    AuthorizationRevisionDO,
)
from module_system.dal.dataobject.permission.menu_do import MenuDO
from module_system.dal.dataobject.permission.role_do import RoleDO
from module_system.dal.dataobject.permission.role_menu_do import RoleMenuDO
from module_system.dal.dataobject.permission.user_role_do import UserRoleDO
from module_system.dal.dataobject.sms.sms_channel_do import SmsChannelDO
from module_system.dal.dataobject.sms.sms_log_do import SmsLogDO
from module_system.dal.dataobject.sms.sms_template_do import SmsTemplateDO
from module_system.dal.dataobject.user.admin_user_do import AdminUserDO
from module_system.definitions.constants.error_code_constants import ErrorCodeConstants
from module_system.definitions.constants.workload_constants import WorkloadConstants
from module_system.definitions.enums.notification.notice_push_status_enum import (
    NoticePushStatusEnum,
)
from module_system.definitions.enums.notification.notice_type_enum import NoticeTypeEnum
from module_system.definitions.enums.notification.notification_channel_enum import (
    NotificationChannelEnum,
)
from module_system.framework.notification.channel.mail_notification_handler import (
    MailNotificationHandler,
)
from module_system.framework.notification.channel.sms_notification_handler import (
    SmsNotificationHandler,
)
from module_system.framework.notification.model.notification_recipient import NotificationRecipient
from module_system.mq.producer.mail.mail_producer_protocol import MailProducerProtocol
from module_system.mq.producer.sms.sms_producer_protocol import SmsProducerProtocol
from module_system.router import routers as system_routers
from module_system.service.mail.mail_send_service_impl import MailSendServiceImpl
from module_system.service.notification.notice_message_service_impl import NoticeMessageServiceImpl
from module_system.service.notification.notification_dispatch_service_impl import (
    NotificationDispatchServiceImpl,
)
from module_system.service.security.rich_text_policy_service_impl import RichTextPolicyServiceImpl
from module_system.service.sms.sms_send_service_impl import SmsSendServiceImpl
from server.bootstrap.bootstrap_step_spec import APP_BOOTSTRAP_STEPS
from server.starter_server import StarterServer

pytestmark = pytest.mark.unit

CHROME_UA = (
    "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
    "(KHTML, like Gecko) Chrome/131.0.0.0 Safari/537.36"
)


def _utc_now() -> datetime:
    return datetime.now(UTC).replace(tzinfo=None)


def _auth(token: str) -> dict[str, str]:
    return {"Authorization": f"Bearer {token}"}


@pytest_asyncio.fixture(scope="module", loop_scope="module")
async def notification_push_env(tmp_path_factory):
    """装配真实安全与数据权限链路的会员通知推送测试环境。"""
    tmp_path = tmp_path_factory.mktemp("member-notification-push")
    db_file = (tmp_path / "notification_push.db").as_posix()
    values = ConfigFactory.values()
    values["modules"]["enabled"] = ["framework", "system", "infra", "member"]
    values["server"]["reload"] = False
    values["log"]["enable_file_overall"] = False
    values["log"]["console_level"] = "WARNING"
    values["banner"]["enabled"] = False
    models = values["config"]["models"]
    models["database"].update(
        enabled=True,
        health_check_enabled=False,
        slow_query_enabled=False,
        id_strategy="snowflake",
        snowflake_machine_id=958,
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
    models["security"].update(
        enabled=True,
        permission_cache_enabled=False,
        bizlog_enabled=False,
        domains=["admin", "member"],
        default_domain="admin",
    )
    models["data_permission"].update(enabled=True, cache_enabled=False)
    models["cache"].update(enabled=False)
    models["protection"].update(enabled=False)
    models["ip"].update(enabled=False)
    models["infra_file_storage"].update(local_root_dir=(tmp_path / "files").as_posix())
    models["system"].update(
        workload_credential=uuid4().hex + uuid4().hex,
        message_signing_key=uuid4().hex + uuid4().hex,
        sms_callback_token=uuid4().hex + uuid4().hex,
        refresh_cookie_secure=False,
        allowed_origins=["http://testserver"],
    )
    models["member_auth"].update(refresh_cookie_secure=False)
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
            "地区与 IP 资源",
            "数据库资源",
            "数据权限",
            "本站安全资源",
            "保护资源",
        }
    )
    runtime_app = StarterServer.create_app(
        base_dir=tmp_path, app_env="dev", environ={}, steps=selected_steps
    )
    do_models = (
        DeptDO,
        AdminUserDO,
        RoleDO,
        UserRoleDO,
        MenuDO,
        RoleMenuDO,
        AuthorizationRevisionDO,
        OAuth2ClientDO,
        OAuth2RefreshTokenDO,
        OAuth2AccessTokenDO,
        NoticeDO,
        NoticeLogDO,
        NoticeMessageDO,
        MailAccountDO,
        MailTemplateDO,
        MailLogDO,
        SmsChannelDO,
        SmsTemplateDO,
        SmsLogDO,
        MemberLevelDO,
        MemberUserDO,
    )

    async with runtime_app.router.lifespan_context(runtime_app):
        application = runtime_app.state.application_context
        container = application.container

        with application.execution():
            security = container.get(SecurityService)
            public_contexts = container.get(PublicRequestContextProvider)
            request_access = container.get(RequestAccessProvider)
            session_provider = container.get(SessionProvider)
            protection = container.get(ProtectionService)
            token_cache_dao = container.get(OAuth2AccessTokenRedisDAO)
            token_cache_dao.delete_many = AsyncMock(return_value=0)
            token_cache_dao.cache_token = AsyncMock(return_value=None)

            mail_producer = container.get(MailProducerProtocol)
            mail_sent_messages = []
            mail_producer.send_mail_message = AsyncMock(
                side_effect=lambda msg: mail_sent_messages.append(msg)
            )
            sms_producer = container.get(SmsProducerProtocol)
            sms_sent_messages = []
            sms_producer.send_sms_message = AsyncMock(
                side_effect=lambda msg: sms_sent_messages.append(msg)
            )

            app_id = security.settings.application_id
            now = _utc_now()
            expires = now + timedelta(hours=2)

            entry = session_provider._transactions.registry.acquire(readonly=False)
            try:

                @event.listens_for(entry.engine.sync_engine, "connect")
                def _enable_fk(dbapi_conn, _):
                    cursor = dbapi_conn.cursor()
                    cursor.execute("PRAGMA foreign_keys=ON")
                    cursor.close()

                async with entry.engine.begin() as conn:
                    await conn.run_sync(
                        lambda sync_conn: AdminUserDO.metadata.create_all(
                            sync_conn, tables=[cls.__table__ for cls in do_models]
                        )
                    )
                    await conn.execute(
                        insert(AuthorizationRevisionDO).values(
                            id=1, revision=1, create_time=now, update_time=now, deleted=False
                        )
                    )
                    await conn.execute(
                        insert(DeptDO).values(
                            [
                                {
                                    "id": 10,
                                    "name": "运营部",
                                    "parent_id": 0,
                                    "sort": 1,
                                    "status": StatusEnum.ENABLE.code,
                                    "create_time": now,
                                    "update_time": now,
                                    "deleted": False,
                                },
                                {
                                    "id": 20,
                                    "name": "研发部",
                                    "parent_id": 0,
                                    "sort": 2,
                                    "status": StatusEnum.ENABLE.code,
                                    "create_time": now,
                                    "update_time": now,
                                    "deleted": False,
                                },
                            ]
                        )
                    )
                    await conn.execute(
                        insert(OAuth2ClientDO).values(
                            [
                                {
                                    "id": 101,
                                    "client_id": "member",
                                    "secret": "member-secret",
                                    "name": "会员端",
                                    "logo": "https://cdn.example.test/member.png",
                                    "status": StatusEnum.ENABLE.code,
                                    "user_type": UserTypeEnum.MEMBER.code,
                                    "access_token_validity_seconds": 1800,
                                    "refresh_token_validity_seconds": 86400,
                                    "redirect_uris": ["https://app.example.test/cb"],
                                    "authorized_grant_types": ["password", "refresh_token"],
                                    "scopes": [],
                                    "credential_revision": 1,
                                    "create_time": now,
                                    "update_time": now,
                                    "deleted": False,
                                },
                                {
                                    "id": 102,
                                    "client_id": "default",
                                    "secret": "admin-secret",
                                    "name": "管理端",
                                    "logo": "https://cdn.example.test/admin.png",
                                    "status": StatusEnum.ENABLE.code,
                                    "user_type": UserTypeEnum.ADMIN.code,
                                    "access_token_validity_seconds": 1800,
                                    "refresh_token_validity_seconds": 86400,
                                    "redirect_uris": ["https://admin.example.test/cb"],
                                    "authorized_grant_types": ["password", "refresh_token"],
                                    "scopes": [],
                                    "credential_revision": 1,
                                    "create_time": now,
                                    "update_time": now,
                                    "deleted": False,
                                },
                            ]
                        )
                    )
                    await conn.execute(
                        insert(MenuDO).values(
                            [
                                {
                                    "id": 5002,
                                    "name": "通知推送",
                                    "permission": "system:notification:send",
                                    "kind": "action",
                                    "data_permission": False,
                                    "sort": 1,
                                    "parent_id": 0,
                                    "status": StatusEnum.ENABLE.code,
                                    "create_time": now,
                                    "update_time": now,
                                    "deleted": False,
                                },
                                {
                                    "id": 5003,
                                    "name": "通知日志查询",
                                    "permission": "system:notification:log:query",
                                    "kind": "action",
                                    "data_permission": False,
                                    "sort": 2,
                                    "parent_id": 0,
                                    "status": StatusEnum.ENABLE.code,
                                    "create_time": now,
                                    "update_time": now,
                                    "deleted": False,
                                },
                                {
                                    "id": 5004,
                                    "name": "通知创建",
                                    "permission": "system:notification:create",
                                    "kind": "action",
                                    "data_permission": False,
                                    "sort": 3,
                                    "parent_id": 0,
                                    "status": StatusEnum.ENABLE.code,
                                    "create_time": now,
                                    "update_time": now,
                                    "deleted": False,
                                },
                                {
                                    "id": 5005,
                                    "name": "通知修改",
                                    "permission": "system:notification:update",
                                    "kind": "action",
                                    "data_permission": False,
                                    "sort": 4,
                                    "parent_id": 0,
                                    "status": StatusEnum.ENABLE.code,
                                    "create_time": now,
                                    "update_time": now,
                                    "deleted": False,
                                },
                            ]
                        )
                    )
                    await conn.execute(
                        insert(AdminUserDO).values(
                            [
                                {
                                    "id": 100,
                                    "username": "admin_all",
                                    "password": "hashed-password",
                                    "nickname": "全范围管理员",
                                    "dept_id": 10,
                                    "status": StatusEnum.ENABLE.code,
                                    "credential_revision": 1,
                                    "authorization_revision": 1,
                                    "post_ids": [],
                                    "create_time": now,
                                    "update_time": now,
                                    "deleted": False,
                                },
                                {
                                    "id": 101,
                                    "username": "admin_dept",
                                    "password": "hashed-password",
                                    "nickname": "运营部推送员",
                                    "dept_id": 10,
                                    "status": StatusEnum.ENABLE.code,
                                    "credential_revision": 1,
                                    "authorization_revision": 1,
                                    "post_ids": [],
                                    "create_time": now,
                                    "update_time": now,
                                    "deleted": False,
                                },
                                {
                                    "id": 102,
                                    "username": "admin_rd",
                                    "password": "hashed-password",
                                    "nickname": "研发部管理员",
                                    "dept_id": 20,
                                    "status": StatusEnum.ENABLE.code,
                                    "credential_revision": 1,
                                    "authorization_revision": 1,
                                    "post_ids": [],
                                    "create_time": now,
                                    "update_time": now,
                                    "deleted": False,
                                },
                            ]
                        )
                    )
                    await conn.execute(
                        insert(RoleDO).values(
                            [
                                {
                                    "id": 6001,
                                    "name": "全范围推送角色",
                                    "code": "notify_all",
                                    "sort": 1,
                                    "data_scope": DataScope.ALL.code,
                                    "data_scope_dept_ids": [],
                                    "builtin": BuiltinTypeEnum.CUSTOM.code,
                                    "status": StatusEnum.ENABLE.code,
                                    "create_time": now,
                                    "update_time": now,
                                    "deleted": False,
                                },
                                {
                                    "id": 6002,
                                    "name": "部门范围推送角色",
                                    "code": "notify_dept",
                                    "sort": 2,
                                    "data_scope": DataScope.DEPT_ONLY.code,
                                    "data_scope_dept_ids": [],
                                    "builtin": BuiltinTypeEnum.CUSTOM.code,
                                    "status": StatusEnum.ENABLE.code,
                                    "create_time": now,
                                    "update_time": now,
                                    "deleted": False,
                                },
                            ]
                        )
                    )
                    await conn.execute(
                        insert(RoleMenuDO).values(
                            [
                                {
                                    "id": 6101,
                                    "role_id": 6001,
                                    "menu_id": 5002,
                                    "create_time": now,
                                    "update_time": now,
                                    "deleted": False,
                                },
                                {
                                    "id": 6102,
                                    "role_id": 6001,
                                    "menu_id": 5003,
                                    "create_time": now,
                                    "update_time": now,
                                    "deleted": False,
                                },
                                {
                                    "id": 6103,
                                    "role_id": 6002,
                                    "menu_id": 5002,
                                    "create_time": now,
                                    "update_time": now,
                                    "deleted": False,
                                },
                                {
                                    "id": 6104,
                                    "role_id": 6002,
                                    "menu_id": 5003,
                                    "create_time": now,
                                    "update_time": now,
                                    "deleted": False,
                                },
                                {
                                    "id": 6105,
                                    "role_id": 6001,
                                    "menu_id": 5004,
                                    "create_time": now,
                                    "update_time": now,
                                    "deleted": False,
                                },
                                {
                                    "id": 6106,
                                    "role_id": 6001,
                                    "menu_id": 5005,
                                    "create_time": now,
                                    "update_time": now,
                                    "deleted": False,
                                },
                            ]
                        )
                    )
                    await conn.execute(
                        insert(UserRoleDO).values(
                            [
                                {
                                    "id": 6201,
                                    "user_id": 100,
                                    "role_id": 6001,
                                    "create_time": now,
                                    "update_time": now,
                                    "deleted": False,
                                },
                                {
                                    "id": 6202,
                                    "user_id": 101,
                                    "role_id": 6002,
                                    "create_time": now,
                                    "update_time": now,
                                    "deleted": False,
                                },
                            ]
                        )
                    )
                    await conn.execute(
                        insert(MemberUserDO).values(
                            [
                                {
                                    "id": 201,
                                    "mobile": "13874295678",
                                    "email": "m201@example.test",
                                    "nickname": "会员甲",
                                    "status": StatusEnum.ENABLE.code,
                                    "credential_revision": 1,
                                    "point": 0,
                                    "experience": 0,
                                    "tag_ids": [],
                                    "create_time": now,
                                    "update_time": now,
                                    "deleted": False,
                                },
                                {
                                    "id": 202,
                                    "mobile": "13911112222",
                                    "email": None,
                                    "nickname": "会员乙无邮箱",
                                    "status": StatusEnum.ENABLE.code,
                                    "credential_revision": 1,
                                    "point": 0,
                                    "experience": 0,
                                    "tag_ids": [],
                                    "create_time": now,
                                    "update_time": now,
                                    "deleted": False,
                                },
                                {
                                    "id": 203,
                                    "mobile": "13933334444",
                                    "email": "m203@example.test",
                                    "nickname": "已禁用会员丙",
                                    "status": StatusEnum.DISABLE.code,
                                    "credential_revision": 1,
                                    "point": 0,
                                    "experience": 0,
                                    "tag_ids": [],
                                    "create_time": now,
                                    "update_time": now,
                                    "deleted": False,
                                },
                                {
                                    "id": 102,
                                    "mobile": "13955556666",
                                    "email": "m102@example.test",
                                    "nickname": "同号会员丁",
                                    "status": StatusEnum.ENABLE.code,
                                    "credential_revision": 1,
                                    "point": 0,
                                    "experience": 0,
                                    "tag_ids": [],
                                    "create_time": now,
                                    "update_time": now,
                                    "deleted": False,
                                },
                            ]
                        )
                    )
                    await conn.execute(
                        insert(MailAccountDO).values(
                            {
                                "id": 801,
                                "mail": "noreply@example.test",
                                "username": "noreply",
                                "password": "secret",
                                "host": "smtp.example.test",
                                "port": 465,
                                "ssl_enable": True,
                                "starttls_enable": False,
                                "create_time": now,
                                "update_time": now,
                                "deleted": False,
                            }
                        )
                    )
                    await conn.execute(
                        insert(MailTemplateDO).values(
                            {
                                "id": 802,
                                "name": "系统通知邮件",
                                "code": "system-notice-mail",
                                "account_id": 801,
                                "nickname": "平台通知",
                                "title": "{title}",
                                "content": "<p>{content}</p>",
                                "params": ["title", "content"],
                                "status": StatusEnum.ENABLE.code,
                                "create_time": now,
                                "update_time": now,
                                "deleted": False,
                            }
                        )
                    )
                    await conn.execute(
                        insert(SmsChannelDO).values(
                            [
                                {
                                    "id": 811,
                                    "signature": "渡山",
                                    "code": "ALIYUN",
                                    "status": StatusEnum.ENABLE.code,
                                    "api_key": "k",
                                    "api_secret": "s",
                                    "create_time": now,
                                    "update_time": now,
                                    "deleted": False,
                                },
                                {
                                    "id": 813,
                                    "signature": "渡山停用",
                                    "code": "ALIYUN",
                                    "status": StatusEnum.DISABLE.code,
                                    "api_key": "k2",
                                    "api_secret": "s2",
                                    "create_time": now,
                                    "update_time": now,
                                    "deleted": False,
                                },
                            ]
                        )
                    )
                    await conn.execute(
                        insert(SmsTemplateDO).values(
                            [
                                {
                                    "id": 812,
                                    "type": 2,
                                    "status": StatusEnum.DISABLE.code,
                                    "code": "tpl_disabled",
                                    "name": "已停用短信模板",
                                    "content": "{title}:{content}",
                                    "params": ["title", "content"],
                                    "api_template_id": "API_DISABLED",
                                    "channel_id": 811,
                                    "channel_code": "ALIYUN",
                                    "create_time": now,
                                    "update_time": now,
                                    "deleted": False,
                                },
                                {
                                    "id": 814,
                                    "type": 2,
                                    "status": StatusEnum.ENABLE.code,
                                    "code": "tpl_disabled_channel",
                                    "name": "停用渠道短信模板",
                                    "content": "{title}:{content}",
                                    "params": ["title", "content"],
                                    "api_template_id": "API_CH_DISABLED",
                                    "channel_id": 813,
                                    "channel_code": "ALIYUN",
                                    "create_time": now,
                                    "update_time": now,
                                    "deleted": False,
                                },
                                {
                                    "id": 815,
                                    "type": 2,
                                    "status": StatusEnum.ENABLE.code,
                                    "code": "tpl_enabled",
                                    "name": "正常短信模板",
                                    "content": "{title}:{content}",
                                    "params": ["title", "content"],
                                    "api_template_id": "API_ENABLED",
                                    "channel_id": 811,
                                    "channel_code": "ALIYUN",
                                    "create_time": now,
                                    "update_time": now,
                                    "deleted": False,
                                },
                            ]
                        )
                    )
                    await conn.execute(
                        insert(NoticeDO).values(
                            [
                                {
                                    "id": 901,
                                    "title": "会员站内通知",
                                    "content": "<p>测试站内推送</p>",
                                    "type": NoticeTypeEnum.SYSTEM.code,
                                    "user_type": UserTypeEnum.MEMBER.code,
                                    "channels": [NotificationChannelEnum.INTERNAL.code],
                                    "mail_account_id": None,
                                    "sms_template_code": None,
                                    "publisher": "运营",
                                    "status": StatusEnum.ENABLE.code,
                                    "builtin": BuiltinTypeEnum.CUSTOM.code,
                                    "create_time": now,
                                    "update_time": now,
                                    "deleted": False,
                                },
                                {
                                    "id": 902,
                                    "title": "会员站内加邮件通知",
                                    "content": "<p>测试站内与邮件推送</p>",
                                    "type": NoticeTypeEnum.SYSTEM.code,
                                    "user_type": UserTypeEnum.MEMBER.code,
                                    "channels": [
                                        NotificationChannelEnum.INTERNAL.code,
                                        NotificationChannelEnum.MAIL.code,
                                    ],
                                    "mail_account_id": 801,
                                    "sms_template_code": None,
                                    "publisher": "运营",
                                    "status": StatusEnum.ENABLE.code,
                                    "builtin": BuiltinTypeEnum.CUSTOM.code,
                                    "create_time": now,
                                    "update_time": now,
                                    "deleted": False,
                                },
                                {
                                    "id": 903,
                                    "title": "会员短信通知(停用模板)",
                                    "content": "测试停用短信模板推送",
                                    "type": NoticeTypeEnum.SYSTEM.code,
                                    "user_type": UserTypeEnum.MEMBER.code,
                                    "channels": [NotificationChannelEnum.SMS.code],
                                    "mail_account_id": None,
                                    "sms_template_code": "tpl_disabled",
                                    "publisher": "运营",
                                    "status": StatusEnum.ENABLE.code,
                                    "builtin": BuiltinTypeEnum.CUSTOM.code,
                                    "create_time": now,
                                    "update_time": now,
                                    "deleted": False,
                                },
                                {
                                    "id": 904,
                                    "title": "管理员站内通知",
                                    "content": "<p>测试管理员站内推送</p>",
                                    "type": NoticeTypeEnum.SYSTEM.code,
                                    "user_type": UserTypeEnum.ADMIN.code,
                                    "channels": [NotificationChannelEnum.INTERNAL.code],
                                    "mail_account_id": None,
                                    "sms_template_code": None,
                                    "publisher": "运营",
                                    "status": StatusEnum.ENABLE.code,
                                    "builtin": BuiltinTypeEnum.CUSTOM.code,
                                    "create_time": now,
                                    "update_time": now,
                                    "deleted": False,
                                },
                                {
                                    "id": 905,
                                    "title": "会员纯邮件通知",
                                    "content": "<p>测试纯邮件推送</p>",
                                    "type": NoticeTypeEnum.SYSTEM.code,
                                    "user_type": UserTypeEnum.MEMBER.code,
                                    "channels": [NotificationChannelEnum.MAIL.code],
                                    "mail_account_id": 801,
                                    "sms_template_code": None,
                                    "publisher": "运营",
                                    "status": StatusEnum.ENABLE.code,
                                    "builtin": BuiltinTypeEnum.CUSTOM.code,
                                    "create_time": now,
                                    "update_time": now,
                                    "deleted": False,
                                },
                                {
                                    "id": 906,
                                    "title": "会员短信通知(停用渠道)",
                                    "content": "测试停用短信渠道推送",
                                    "type": NoticeTypeEnum.SYSTEM.code,
                                    "user_type": UserTypeEnum.MEMBER.code,
                                    "channels": [NotificationChannelEnum.SMS.code],
                                    "mail_account_id": None,
                                    "sms_template_code": "tpl_disabled_channel",
                                    "publisher": "运营",
                                    "status": StatusEnum.ENABLE.code,
                                    "builtin": BuiltinTypeEnum.CUSTOM.code,
                                    "create_time": now,
                                    "update_time": now,
                                    "deleted": False,
                                },
                            ]
                        )
                    )

                    raw_tokens = {
                        "member_201": "M-201-PUSH-" + "a" * 30,
                        "admin_all": "A-100-ALL-" + "d" * 30,
                        "admin_dept": "A-101-DEPT-" + "e" * 30,
                    }
                    await conn.execute(
                        insert(OAuth2AccessTokenDO).values(
                            [
                                {
                                    "id": 8101,
                                    "application_id": app_id,
                                    "domain": "member",
                                    "token_digest": OpaqueToken.digest(raw_tokens["member_201"]),
                                    "family_id": "fam-8101",
                                    "user_id": 201,
                                    "user_type": UserTypeEnum.MEMBER.code,
                                    "user_info": {"user_agent": CHROME_UA, "ipaddr": "10.0.1.1"},
                                    "client_id": "member",
                                    "scopes": [],
                                    "credential_revision": 1,
                                    "revoked": False,
                                    "expires_time": expires,
                                    "create_time": now,
                                    "update_time": now,
                                    "deleted": False,
                                },
                                {
                                    "id": 8301,
                                    "application_id": app_id,
                                    "domain": "admin",
                                    "token_digest": OpaqueToken.digest(raw_tokens["admin_all"]),
                                    "family_id": "fam-8301",
                                    "user_id": 100,
                                    "user_type": UserTypeEnum.ADMIN.code,
                                    "user_info": {"user_agent": CHROME_UA, "ipaddr": "10.0.1.10"},
                                    "client_id": "default",
                                    "scopes": [],
                                    "credential_revision": 1,
                                    "revoked": False,
                                    "expires_time": expires,
                                    "create_time": now,
                                    "update_time": now,
                                    "deleted": False,
                                },
                                {
                                    "id": 8302,
                                    "application_id": app_id,
                                    "domain": "admin",
                                    "token_digest": OpaqueToken.digest(raw_tokens["admin_dept"]),
                                    "family_id": "fam-8302",
                                    "user_id": 101,
                                    "user_type": UserTypeEnum.ADMIN.code,
                                    "user_info": {"user_agent": CHROME_UA, "ipaddr": "10.0.1.11"},
                                    "client_id": "default",
                                    "scopes": [],
                                    "credential_revision": 1,
                                    "revoked": False,
                                    "expires_time": expires,
                                    "create_time": now,
                                    "update_time": now,
                                    "deleted": False,
                                },
                            ]
                        )
                    )
            finally:
                entry.release()

            http_app = FastAPI()
            http_app.state.security = security
            http_app.state.application_context = application
            http_app.state.protection = protection
            http_app.state.web_trusted_proxies = ()
            http_app.state.web_logging_owner = None
            GlobalExceptionHandler().register(http_app)

            @http_app.middleware("http")
            async def _bind_execution(request: Request, call_next):
                with application.execution():
                    return await call_next(request)

            http_app.add_middleware(RequestContextMiddleware, access_log_enabled=False)

            access_guard = SecurityAccess(
                public_contexts=public_contexts,
                service=security,
                request_access=request_access,
            )
            registrar = RouteRegistrar(http_app, access_provider=access_guard)
            registrar.policy_validator = access_guard.validate_policy
            registrar.public_context_parameters = public_contexts.parameters
            for router in system_routers:
                registrar.include(RouterRegistration(router=router))
            registrar.seal()

            async with AsyncClient(
                transport=ASGITransport(app=http_app, raise_app_exceptions=False),
                base_url="http://testserver",
            ) as client:
                yield SimpleNamespace(
                    app=http_app,
                    client=client,
                    tokens=raw_tokens,
                    container=container,
                    session_provider=session_provider,
                    mail_sent_messages=mail_sent_messages,
                    sms_sent_messages=sms_sent_messages,
                )


def test_member_notice_workload_capabilities_only_grant_minimal_tables_and_actions():
    """会员通知推送与日志读取工作负载仅授予必要表与最小动作集合。"""
    push_cap = WorkloadConstants.CAPABILITIES["system.notification.member.push"]
    read_cap = WorkloadConstants.CAPABILITIES["system.notification.member.log.read"]
    assert push_cap["source"] == "module_system"
    assert push_cap["resources"] == {
        "system_notification_notice_log": frozenset({"insert", "select", "update"}),
        "system_notification_message": frozenset({"insert"}),
    }
    assert read_cap["source"] == "module_system"
    assert read_cap["resources"] == {
        "system_notification_message": frozenset({"select"}),
    }


@pytest.mark.asyncio(loop_scope="module")
async def test_dept_scope_admin_can_push_member_notice_and_read_log_messages(
    notification_push_env,
):
    """部门数据范围管理员可成功推送会员通知，并在日志详情中看到全部会员站内信明细。"""
    push_resp = await notification_push_env.client.post(
        "/admin-api/system/notification/push-targets",
        headers=_auth(notification_push_env.tokens["admin_dept"]),
        json={"id": "901", "userIds": ["201", "102"], "deptIds": []},
    )
    push_body = push_resp.json()
    assert push_body["code"] == 0, f"部门数据范围管理员推送会员通知失败：{push_body}"

    entry = notification_push_env.session_provider._transactions.registry.acquire(readonly=True)
    try:
        async with entry.engine.connect() as conn:
            log_id = (
                await conn.execute(select(NoticeLogDO.id).order_by(NoticeLogDO.id.desc()).limit(1))
            ).scalar_one()
    finally:
        entry.release()

    detail_resp = await notification_push_env.client.get(
        "/admin-api/system/notification/log/get",
        params={"id": str(log_id)},
        headers=_auth(notification_push_env.tokens["admin_dept"]),
    )
    detail_body = detail_resp.json()
    assert detail_body["code"] == 0, detail_body
    messages = detail_body["data"]["messages"]
    assert sorted(m["userId"] for m in messages) == ["102", "201"]
    assert {m["userType"] for m in messages} == {UserTypeEnum.MEMBER.code}
    assert {m["nickname"] for m in messages} == {"会员甲", "同号会员丁"}


@pytest.mark.asyncio(loop_scope="module")
async def test_dept_scope_admin_keeps_admin_notice_data_permission_isolated(
    notification_push_env,
):
    """管理员类型通知仍保持原有数据权限：部门管理员看不到其他部门管理员的站内信，也不得跨部门写入。"""
    # 全范围管理员向运营部(101)与研发部(102)两位管理员推送管理员通知
    all_push = await notification_push_env.client.post(
        "/admin-api/system/notification/push-targets",
        headers=_auth(notification_push_env.tokens["admin_all"]),
        json={"id": "904", "userIds": ["101", "102"], "deptIds": []},
    )
    assert all_push.json()["code"] == 0, all_push.json()

    entry = notification_push_env.session_provider._transactions.registry.acquire(readonly=True)
    try:
        async with entry.engine.connect() as conn:
            admin_log_id = (
                await conn.execute(
                    select(NoticeLogDO.id)
                    .where(NoticeLogDO.notice_id == 904)
                    .order_by(NoticeLogDO.id.desc())
                    .limit(1)
                )
            ).scalar_one()
    finally:
        entry.release()

    # 运营部 DEPT_ONLY 管理员(101) 查该管理员日志详情，只应看到本部门管理员 101，看不到研发部管理员 102
    detail_resp = await notification_push_env.client.get(
        "/admin-api/system/notification/log/get",
        params={"id": str(admin_log_id)},
        headers=_auth(notification_push_env.tokens["admin_dept"]),
    )
    detail_body = detail_resp.json()
    assert detail_body["code"] == 0, detail_body
    assert [m["userId"] for m in detail_body["data"]["messages"]] == ["101"]

    # 运营部 DEPT_ONLY 管理员(101) 尝试向研发部管理员(102) 推送管理员通知，仍应被数据权限拒绝
    cross_dept_push = await notification_push_env.client.post(
        "/admin-api/system/notification/push-targets",
        headers=_auth(notification_push_env.tokens["admin_dept"]),
        json={"id": "904", "userIds": ["102"], "deptIds": []},
    )
    assert cross_dept_push.json()["code"] != 0, cross_dept_push.json()


@pytest.mark.asyncio(loop_scope="module")
async def test_push_member_notice_rejects_when_all_target_members_disabled(
    notification_push_env,
):
    """目标会员全部已禁用时不得写入站内信，日志记为跳过并注明会员已禁用，接口返回失败。"""
    logs: list[str] = []
    sink_id = logger.add(lambda message: logs.append(str(message)), level="INFO")
    try:
        resp = await notification_push_env.client.post(
            "/admin-api/system/notification/push-targets",
            headers=_auth(notification_push_env.tokens["admin_all"]),
            json={"id": "901", "userIds": ["203"], "deptIds": []},
        )
    finally:
        logger.remove(sink_id)

    body = resp.json()
    assert body["code"] != 0, f"全部禁用会员推送不应返回成功：{body}"

    entry = notification_push_env.session_provider._transactions.registry.acquire(readonly=True)
    try:
        async with entry.engine.connect() as conn:
            msg_count = len(
                (
                    await conn.execute(
                        select(NoticeMessageDO.id).where(
                            NoticeMessageDO.user_id == 203,
                            NoticeMessageDO.user_type == UserTypeEnum.MEMBER.code,
                        )
                    )
                ).all()
            )
            latest_log = (
                (
                    await conn.execute(
                        select(
                            NoticeLogDO.id,
                            NoticeLogDO.total_count,
                            NoticeLogDO.success_count,
                            NoticeLogDO.fail_count,
                            NoticeLogDO.push_status,
                        )
                        .order_by(NoticeLogDO.id.desc())
                        .limit(1)
                    )
                )
                .mappings()
                .one()
            )
    finally:
        entry.release()

    assert msg_count == 0
    assert latest_log["total_count"] == 1
    assert latest_log["success_count"] == 0
    assert latest_log["push_status"] == NoticePushStatusEnum.ALL_FAILED.code
    assert any("跳过" in line and "会员已禁用" in line for line in logs), logs


@pytest.mark.asyncio(loop_scope="module")
async def test_push_member_notice_skips_disabled_members_and_records_skip_reason(
    notification_push_env,
):
    """混合推送启用与禁用会员时，仅给启用会员写入站内信，禁用会员记跳过并写明原因。"""
    logs: list[str] = []
    sink_id = logger.add(lambda message: logs.append(str(message)), level="INFO")
    try:
        resp = await notification_push_env.client.post(
            "/admin-api/system/notification/push-targets",
            headers=_auth(notification_push_env.tokens["admin_all"]),
            json={"id": "901", "userIds": ["201", "203"], "deptIds": []},
        )
    finally:
        logger.remove(sink_id)

    body = resp.json()
    assert body["code"] == 0, body

    entry = notification_push_env.session_provider._transactions.registry.acquire(readonly=True)
    try:
        async with entry.engine.connect() as conn:
            latest_log = (
                (
                    await conn.execute(
                        select(
                            NoticeLogDO.id,
                            NoticeLogDO.total_count,
                            NoticeLogDO.success_count,
                            NoticeLogDO.fail_count,
                            NoticeLogDO.push_status,
                        )
                        .order_by(NoticeLogDO.id.desc())
                        .limit(1)
                    )
                )
                .mappings()
                .one()
            )
            msg_user_ids = list(
                (
                    await conn.execute(
                        select(NoticeMessageDO.user_id).where(
                            NoticeMessageDO.notice_log_id == latest_log["id"]
                        )
                    )
                )
                .scalars()
                .all()
            )
    finally:
        entry.release()

    assert latest_log["total_count"] == 2
    assert latest_log["success_count"] == 1
    assert msg_user_ids == [201]
    assert any("跳过" in line and "会员已禁用" in line for line in logs), logs


@pytest.mark.asyncio(loop_scope="module")
async def test_notice_log_detail_retains_historical_disabled_member_nickname(
    notification_push_env,
):
    """会员推送后被禁用时，日志详情仍能通过 MemberRecipientProvider 回显其历史昵称。"""
    push_resp = await notification_push_env.client.post(
        "/admin-api/system/notification/push-targets",
        headers=_auth(notification_push_env.tokens["admin_all"]),
        json={"id": "901", "userIds": ["201"], "deptIds": []},
    )
    assert push_resp.json()["code"] == 0, push_resp.json()

    entry = notification_push_env.session_provider._transactions.registry.acquire(readonly=False)
    try:
        async with entry.engine.begin() as conn:
            log_id = (
                await conn.execute(select(NoticeLogDO.id).order_by(NoticeLogDO.id.desc()).limit(1))
            ).scalar_one()
            await conn.execute(
                update(MemberUserDO)
                .where(MemberUserDO.id == 201)
                .values(status=StatusEnum.DISABLE.code)
            )
    finally:
        entry.release()

    try:
        detail_resp = await notification_push_env.client.get(
            "/admin-api/system/notification/log/get",
            params={"id": str(log_id)},
            headers=_auth(notification_push_env.tokens["admin_dept"]),
        )
        detail_body = detail_resp.json()
        assert detail_body["code"] == 0, detail_body
        assert detail_body["data"]["messages"][0]["userId"] == "201"
        assert detail_body["data"]["messages"][0]["nickname"] == "会员甲"
    finally:
        entry = notification_push_env.session_provider._transactions.registry.acquire(
            readonly=False
        )
        try:
            async with entry.engine.begin() as conn:
                await conn.execute(
                    update(MemberUserDO)
                    .where(MemberUserDO.id == 201)
                    .values(status=StatusEnum.ENABLE.code)
                )
        finally:
            entry.release()


@pytest.mark.asyncio(loop_scope="module")
async def test_admin_and_app_update_read_reject_more_than_100_ids(notification_push_env):
    """管理端与会员端批量标已读单次最多 100 个编号，超过时返回 422 参数错误。"""
    ids_100 = [str(i) for i in range(1, 101)]
    ids_101 = [str(i) for i in range(1, 102)]

    admin_ok = await notification_push_env.client.put(
        "/admin-api/system/notification/message/update-read",
        headers=_auth(notification_push_env.tokens["admin_all"]),
        json={"ids": ids_100},
    )
    assert admin_ok.json()["code"] == 0, admin_ok.json()

    admin_over = await notification_push_env.client.put(
        "/admin-api/system/notification/message/update-read",
        headers=_auth(notification_push_env.tokens["admin_all"]),
        json={"ids": ids_101},
    )
    assert admin_over.json()["code"] == 422, admin_over.json()

    app_ok = await notification_push_env.client.put(
        "/app-api/system/notification/message/update-read",
        headers=_auth(notification_push_env.tokens["member_201"]),
        json={"ids": ids_100},
    )
    assert app_ok.json()["code"] == 0, app_ok.json()

    app_over = await notification_push_env.client.put(
        "/app-api/system/notification/message/update-read",
        headers=_auth(notification_push_env.tokens["member_201"]),
        json={"ids": ids_101},
    )
    assert app_over.json()["code"] == 422, app_over.json()


@pytest.mark.asyncio(loop_scope="module")
async def test_notice_send_request_enforces_user_ids_and_dept_ids_limits(notification_push_env):
    """通知推送请求对象限制 userIds 最多 1000 个、deptIds 最多 100 个。"""
    valid = NoticeSendReqVO.model_validate(
        {
            "id": "901",
            "userIds": [str(i) for i in range(1, 1001)],
            "deptIds": [str(i) for i in range(1, 101)],
        }
    )
    assert len(valid.user_ids) == 1000
    assert len(valid.dept_ids) == 100

    with pytest.raises(ValidationError):
        NoticeSendReqVO.model_validate(
            {"id": "901", "userIds": [str(i) for i in range(1, 1002)], "deptIds": []}
        )

    with pytest.raises(ValidationError):
        NoticeSendReqVO.model_validate(
            {"id": "901", "userIds": [], "deptIds": [str(i) for i in range(1, 102)]}
        )

    over_users = await notification_push_env.client.post(
        "/admin-api/system/notification/push-targets",
        headers=_auth(notification_push_env.tokens["admin_all"]),
        json={"id": "901", "userIds": [str(i) for i in range(1, 1002)], "deptIds": []},
    )
    assert over_users.json()["code"] == 422, over_users.json()

    over_depts = await notification_push_env.client.post(
        "/admin-api/system/notification/push-targets",
        headers=_auth(notification_push_env.tokens["admin_all"]),
        json={"id": "904", "userIds": [], "deptIds": [str(i) for i in range(1, 102)]},
    )
    assert over_depts.json()["code"] == 422, over_depts.json()


@pytest.mark.asyncio(loop_scope="module")
async def test_member_mixed_channel_push_with_missing_email_returns_summary_not_503(
    notification_push_env,
):
    """混合推送中部分会员缺少邮箱而跳过时不算失败，接口返回 0 与完整推送摘要。"""
    before_mails = len(notification_push_env.mail_sent_messages)
    resp = await notification_push_env.client.post(
        "/admin-api/system/notification/push-targets",
        headers=_auth(notification_push_env.tokens["admin_all"]),
        json={"id": "902", "userIds": ["201", "202"], "deptIds": []},
    )
    after_mails = len(notification_push_env.mail_sent_messages)
    body = resp.json()
    assert body["code"] == 0, f"部分会员无邮箱跳过不应返回错误：{body}"
    assert after_mails - before_mails == 1
    data = body["data"]
    assert isinstance(data, dict)
    assert isinstance(data["noticeLogId"], str) and data["noticeLogId"].isdigit()
    assert data["totalCount"] == 2
    assert data["successCount"] == 2
    assert data["skippedCount"] == 0
    assert data["failCount"] == 0

    entry = notification_push_env.session_provider._transactions.registry.acquire(readonly=True)
    try:
        async with entry.engine.connect() as conn:
            log_row = (
                (
                    await conn.execute(
                        select(
                            NoticeLogDO.total_count,
                            NoticeLogDO.success_count,
                            NoticeLogDO.fail_count,
                            NoticeLogDO.push_status,
                        ).where(NoticeLogDO.id == int(data["noticeLogId"]))
                    )
                )
                .mappings()
                .one()
            )
    finally:
        entry.release()
    assert log_row["total_count"] == 2
    assert log_row["success_count"] == 2
    assert log_row["fail_count"] == 0
    assert log_row["push_status"] == NoticePushStatusEnum.ALL_SUCCESS.code


@pytest.mark.asyncio(loop_scope="module")
async def test_push_returns_503_only_when_all_recipients_fail_all_channels(
    notification_push_env, monkeypatch
):
    """仅当所有收件人在所有渠道均未送达时返回 503，其余部分送达场景均返回成功摘要。"""
    # 1. 纯邮件通知推给唯一无邮箱会员 -> 全部未送达 -> 返回 503
    all_skipped = await notification_push_env.client.post(
        "/admin-api/system/notification/push-targets",
        headers=_auth(notification_push_env.tokens["admin_all"]),
        json={"id": "905", "userIds": ["202"], "deptIds": []},
    )
    assert all_skipped.json()["code"] == 503, all_skipped.json()

    # 2. 纯邮件通知推给有邮箱(201)+无邮箱(202) -> 201 送达 -> 返回成功摘要
    partial_mail = await notification_push_env.client.post(
        "/admin-api/system/notification/push-targets",
        headers=_auth(notification_push_env.tokens["admin_all"]),
        json={"id": "905", "userIds": ["201", "202"], "deptIds": []},
    )
    partial_body = partial_mail.json()
    assert partial_body["code"] == 0, partial_body
    assert partial_body["data"]["totalCount"] == 2
    assert partial_body["data"]["successCount"] == 1
    assert partial_body["data"]["skippedCount"] == 1
    assert partial_body["data"]["failCount"] == 0

    # 3. 站内信+邮件推送中邮件渠道抛异常，但站内信已送达 -> 返回成功摘要且 failCount=1
    async def broken_mail_send(*args, **kwargs):
        raise RuntimeError("mail broker down")

    monkeypatch.setattr(MailNotificationHandler, "send", broken_mail_send)
    partial_fail = await notification_push_env.client.post(
        "/admin-api/system/notification/push-targets",
        headers=_auth(notification_push_env.tokens["admin_all"]),
        json={"id": "902", "userIds": ["201"], "deptIds": []},
    )
    pf_body = partial_fail.json()
    assert pf_body["code"] == 0, pf_body
    assert pf_body["data"]["totalCount"] == 1
    assert pf_body["data"]["successCount"] == 1
    assert pf_body["data"]["skippedCount"] == 0
    assert pf_body["data"]["failCount"] == 1

    entry = notification_push_env.session_provider._transactions.registry.acquire(readonly=True)
    try:
        async with entry.engine.connect() as conn:
            pf_log = (
                (
                    await conn.execute(
                        select(NoticeLogDO.push_status, NoticeLogDO.fail_count).where(
                            NoticeLogDO.id == int(pf_body["data"]["noticeLogId"])
                        )
                    )
                )
                .mappings()
                .one()
            )
    finally:
        entry.release()
    assert pf_log["fail_count"] == 1
    assert pf_log["push_status"] == NoticePushStatusEnum.PARTIAL_FAIL.code


@pytest.mark.asyncio(loop_scope="module")
async def test_push_targets_rejects_duplicate_submission_via_idempotent_guard(
    notification_push_env, monkeypatch
):
    """推送接口通过框架 @idempotent 屏障按认证主体与归一化目标拦截重复提交。"""
    seen: set[tuple] = set()
    guard_calls: list[tuple] = []

    @asynccontextmanager
    async def fake_guard(operation, subject, values, *, rule=None, release_on=()):
        key = (
            operation,
            subject.kind,
            subject.identifier,
            subject.realm,
            values["id"],
            tuple(values["user_ids"]),
            tuple(values["dept_ids"]),
        )
        guard_calls.append((operation, subject, values))
        if key in seen:
            raise ProtectionException(ProtectionErrorCodes.DUPLICATE, retry_after=5000)
        seen.add(key)
        yield None

    monkeypatch.setattr(notification_push_env.app.state.protection.idempotency, "guard", fake_guard)

    first = await notification_push_env.client.post(
        "/admin-api/system/notification/push-targets",
        headers=_auth(notification_push_env.tokens["admin_all"]),
        json={"id": "901", "userIds": ["202", "201"], "deptIds": []},
    )
    assert first.json()["code"] == 0, first.json()

    # 顺序不同但目标一致的重复提交应被幂等屏障拒绝
    duplicate = await notification_push_env.client.post(
        "/admin-api/system/notification/push-targets",
        headers=_auth(notification_push_env.tokens["admin_all"]),
        json={"id": "901", "userIds": ["201", "202", "201"], "deptIds": []},
    )
    assert duplicate.json()["code"] == ProtectionErrorCodes.DUPLICATE.code, duplicate.json()
    assert len(guard_calls) == 2
    assert guard_calls[0][0] == "system.notification.push_targets"
    assert guard_calls[0][1].kind == "principal"
    assert guard_calls[0][1].identifier == "100"
    assert guard_calls[0][1].realm == "account"


@pytest.mark.asyncio(loop_scope="module")
async def test_sms_push_fails_all_recipients_when_template_disabled(
    notification_push_env, monkeypatch
):
    """短信模板停用时，在进入逐人循环前即拒绝并标记全部收件人失败，不写虚假成功日志。"""
    notification_push_env.sms_sent_messages.clear()
    captured_results = []
    original_send = SmsNotificationHandler.send

    async def spy_send(self, *args, **kwargs):
        result = await original_send(self, *args, **kwargs)
        captured_results.append(result)
        return result

    monkeypatch.setattr(SmsNotificationHandler, "send", spy_send)

    entry = notification_push_env.session_provider._transactions.registry.acquire(readonly=True)
    try:
        async with entry.engine.connect() as conn:
            sms_log_before = (await conn.execute(select(SmsLogDO.id))).scalars().all()
    finally:
        entry.release()

    resp = await notification_push_env.client.post(
        "/admin-api/system/notification/push-targets",
        headers=_auth(notification_push_env.tokens["admin_all"]),
        json={"id": "903", "userIds": ["201", "202"], "deptIds": []},
    )
    assert resp.json()["code"] == 503, resp.json()
    assert len(notification_push_env.sms_sent_messages) == 0

    entry = notification_push_env.session_provider._transactions.registry.acquire(readonly=True)
    try:
        async with entry.engine.connect() as conn:
            sms_log_after = (await conn.execute(select(SmsLogDO.id))).scalars().all()
            log_row = (
                (
                    await conn.execute(
                        select(
                            NoticeLogDO.total_count,
                            NoticeLogDO.success_count,
                            NoticeLogDO.fail_count,
                            NoticeLogDO.push_status,
                        )
                        .where(NoticeLogDO.notice_id == 903)
                        .order_by(NoticeLogDO.id.desc())
                        .limit(1)
                    )
                )
                .mappings()
                .one()
            )
    finally:
        entry.release()

    assert len(sms_log_after) == len(sms_log_before)
    assert log_row["total_count"] == 2
    assert log_row["success_count"] == 0
    assert log_row["fail_count"] == 2
    assert log_row["push_status"] == NoticePushStatusEnum.ALL_FAILED.code
    assert len(captured_results) == 1
    assert captured_results[0].success_user_ids == set()
    assert captured_results[0].failed_user_ids == {201, 202}
    assert any("短信模板" in reason for reason in captured_results[0].failure_reasons)


@pytest.mark.asyncio(loop_scope="module")
async def test_sms_push_fails_all_recipients_when_channel_disabled(
    notification_push_env, monkeypatch
):
    """短信渠道停用时，在进入逐人循环前即拒绝并标记全部收件人失败，原因明确指向渠道停用。"""
    notification_push_env.sms_sent_messages.clear()
    captured_results = []
    original_send = SmsNotificationHandler.send

    async def spy_send(self, *args, **kwargs):
        result = await original_send(self, *args, **kwargs)
        captured_results.append(result)
        return result

    monkeypatch.setattr(SmsNotificationHandler, "send", spy_send)

    resp = await notification_push_env.client.post(
        "/admin-api/system/notification/push-targets",
        headers=_auth(notification_push_env.tokens["admin_all"]),
        json={"id": "906", "userIds": ["201", "202"], "deptIds": []},
    )
    assert resp.json()["code"] == 503, resp.json()
    assert len(notification_push_env.sms_sent_messages) == 0
    assert len(captured_results) == 1
    assert captured_results[0].success_user_ids == set()
    assert captured_results[0].failed_user_ids == {201, 202}
    assert any("短信渠道" in reason for reason in captured_results[0].failure_reasons)


@pytest.mark.asyncio
async def test_member_mail_push_reuses_template_account_and_sanitized_content_across_recipients(
    monkeypatch,
):
    """会员邮件推送循环前仅查一次模板与账号并净化一次正文，循环内逐人写日志入队。"""
    database = SimpleNamespace(transaction=lambda **kwargs: nullcontext())
    monkeypatch.setattr(ApplicationContext, "lookup", lambda kind: database)

    template = MailTemplateDO(
        id=802,
        name="系统通知邮件",
        code="system-notice-mail",
        account_id=801,
        nickname="系统通知",
        title="{title}",
        content="<div>{content}</div>",
        params=["title", "content"],
        status=StatusEnum.ENABLE.code,
    )
    account = MailAccountDO(
        id=801,
        mail="noreply@example.com",
        username="noreply",
        password="secret",
        host="smtp.example.com",
        port=465,
        ssl_enable=True,
        starttls_enable=False,
    )
    policy = RichTextPolicyServiceImpl()
    sanitize_spy = Mock(side_effect=policy.sanitize)

    mail_service = MailSendServiceImpl()
    mail_service.mail_template_service = SimpleNamespace(
        get_mail_template_by_code=AsyncMock(return_value=template),
        format_mail_template_content=lambda text, params: text.format(**params),
    )
    mail_service.mail_account_service = SimpleNamespace(
        get_mail_account=AsyncMock(return_value=account),
    )
    mail_service.rich_text_policy = SimpleNamespace(sanitize=sanitize_spy)
    mail_service.mail_log_service = SimpleNamespace(
        create_multiple_mail_log=AsyncMock(side_effect=[101, 102]),
    )
    mail_service.mail_producer = SimpleNamespace(send_mail_message=AsyncMock())

    handler = MailNotificationHandler()
    handler.mail_send_service = mail_service
    notice = NoticeDO(
        id=905,
        title="系统升级通知",
        content="<p><script>alert(1)</script><strong>升级正文</strong></p>",
        type=NoticeTypeEnum.SYSTEM.code,
        user_type=UserTypeEnum.MEMBER.code,
        channels=[NotificationChannelEnum.MAIL.code],
        mail_account_id=801,
    )
    users = [
        NotificationRecipient(id=201, email="m201@example.com"),
        NotificationRecipient(id=202, email=None),
        NotificationRecipient(id=204, email="m204@example.com"),
    ]

    result = await handler.send(notice, users)

    assert result.success_user_ids == {201, 204}
    assert result.skipped_user_ids == {202}
    assert result.failed_user_ids == set()
    assert mail_service.mail_template_service.get_mail_template_by_code.await_count == 1
    assert mail_service.mail_account_service.get_mail_account.await_count == 1
    assert sanitize_spy.call_count == 1
    assert mail_service.mail_log_service.create_multiple_mail_log.await_count == 2
    assert mail_service.mail_producer.send_mail_message.await_count == 2
    for call in mail_service.mail_producer.send_mail_message.await_args_list:
        assert "<script>" not in call.args[0].content
        assert "<strong>升级正文</strong>" in call.args[0].content


@pytest.mark.asyncio
async def test_sms_push_reuses_template_and_channel_across_recipients(monkeypatch):
    """短信推送循环前仅查一次模板与渠道并格式化一次内容，循环内逐人写日志入队。"""
    database = SimpleNamespace(transaction=lambda **kwargs: nullcontext())
    monkeypatch.setattr(ApplicationContext, "lookup", lambda kind: database)

    template = SmsTemplateDO(
        id=815,
        type=2,
        status=StatusEnum.ENABLE.code,
        code="tpl_enabled",
        name="启用短信模板",
        content="{title}:{content}",
        params=["title", "content"],
        api_template_id="API_ENABLED",
        channel_id=811,
        channel_code="ALIYUN",
    )
    channel = SmsChannelDO(
        id=811,
        signature="测试签名",
        code="ALIYUN",
        status=StatusEnum.ENABLE.code,
        api_key="test-key",
        api_secret="test-secret",
    )
    format_spy = Mock(side_effect=lambda text, params: text.format(**params))

    sms_service = SmsSendServiceImpl()
    sms_service.environment = ApplicationEnvironmentEnum.TEST
    sms_service.sms_template_service = SimpleNamespace(
        get_sms_template_by_code=AsyncMock(return_value=template),
        format_sms_template_content=format_spy,
    )
    sms_service.sms_channel_service = SimpleNamespace(
        get_sms_channel=AsyncMock(return_value=channel),
    )
    sms_service.sms_log_service = SimpleNamespace(
        create_sms_log=AsyncMock(side_effect=[201, 202]),
    )
    sms_service.sms_producer = SimpleNamespace(send_sms_message=AsyncMock())

    handler = SmsNotificationHandler()
    handler.sms_send_service = sms_service
    notice = NoticeDO(
        id=907,
        title="活动提醒",
        content="今晚八点开抢",
        type=NoticeTypeEnum.SYSTEM.code,
        user_type=UserTypeEnum.MEMBER.code,
        channels=[NotificationChannelEnum.SMS.code],
        sms_template_code="tpl_enabled",
    )
    users = [
        NotificationRecipient(id=201, mobile="13800000201"),
        NotificationRecipient(id=202, mobile="13800000202"),
        NotificationRecipient(id=203, mobile=None),
    ]

    result = await handler.send(notice, users)

    assert result.success_user_ids == {201, 202}
    assert result.skipped_user_ids == {203}
    assert result.failed_user_ids == set()
    assert sms_service.sms_template_service.get_sms_template_by_code.await_count == 1
    assert sms_service.sms_channel_service.get_sms_channel.await_count == 1
    assert format_spy.call_count == 1
    assert sms_service.sms_log_service.create_sms_log.await_count == 2
    assert sms_service.sms_producer.send_sms_message.await_count == 2


@pytest.mark.asyncio
async def test_notice_message_creation_sanitizes_content_once_across_recipients(monkeypatch):
    """站内信逐人创建前仅净化一次正文并在循环内复用，保持逐条写入。"""
    database = SimpleNamespace(transaction=lambda **kwargs: nullcontext())
    monkeypatch.setattr(ApplicationContext, "lookup", lambda kind: database)

    policy = RichTextPolicyServiceImpl()
    sanitize_spy = Mock(side_effect=policy.sanitize)
    next_id = iter([501, 502, 503])

    async def fake_insert(row: NoticeMessageDO) -> None:
        row.id = next(next_id)

    message_service = NoticeMessageServiceImpl()
    message_service.rich_text_policy = SimpleNamespace(sanitize=sanitize_spy)
    message_service.notice_message_mapper = SimpleNamespace(
        insert=AsyncMock(side_effect=fake_insert)
    )

    dispatcher = NotificationDispatchServiceImpl()
    dispatcher.notice_message_service = message_service

    notice = NoticeDO(
        id=901,
        title="安全提示",
        content="<p><script>alert(1)</script><strong>正文内容</strong></p>",
        type=NoticeTypeEnum.SYSTEM.code,
        user_type=UserTypeEnum.MEMBER.code,
        channels=[NotificationChannelEnum.INTERNAL.code],
    )
    users = [
        NotificationRecipient(id=201),
        NotificationRecipient(id=202),
        NotificationRecipient(id=204),
    ]

    message_ids, failed_ids, unknown_ids = await dispatcher._create_notice_messages(
        notice, users, 88, None
    )

    assert message_ids == {201: 501, 202: 502, 204: 503}
    assert failed_ids == set()
    assert unknown_ids == set()
    assert sanitize_spy.call_count == 1
    assert message_service.notice_message_mapper.insert.await_count == 3
    for call in message_service.notice_message_mapper.insert.await_args_list:
        assert call.args[0].notice_content == "<p><strong>正文内容</strong></p>"


@pytest.mark.asyncio
async def test_mail_and_sms_handlers_log_only_exception_type_or_error_code():
    """邮件与短信处理器捕获异常时仅记异常类型或业务错误码，不把原始异常内容写入日志。"""
    records: list[str] = []
    sink_id = logger.add(lambda message: records.append(str(message)), level="WARNING")
    try:
        mail_handler = MailNotificationHandler()
        mail_handler.mail_send_service = SimpleNamespace(
            prepare_mail_from_account=AsyncMock(return_value=SimpleNamespace()),
            send_prepared_multiple_mail=AsyncMock(
                side_effect=[
                    RuntimeError("SQL params email=secret-member@example.test"),
                    ServiceException(ErrorCodeConstants.MAIL_TEMPLATE_DISABLED),
                    RuntimeError("SQL params email=secret-admin@example.test"),
                ]
            ),
            send_multiple_mail_from_account=AsyncMock(),
        )
        member_mail_notice = NoticeDO(
            id=911,
            title="会员邮件测试",
            content="<p>测试</p>",
            type=NoticeTypeEnum.SYSTEM.code,
            user_type=UserTypeEnum.MEMBER.code,
            channels=[NotificationChannelEnum.MAIL.code],
            mail_account_id=801,
        )
        await mail_handler.send(
            member_mail_notice,
            [
                NotificationRecipient(id=201, email="secret-member@example.test"),
                NotificationRecipient(id=202, email="other@example.test"),
            ],
        )
        admin_mail_notice = NoticeDO(
            id=912,
            title="管理员邮件测试",
            content="<p>测试</p>",
            type=NoticeTypeEnum.SYSTEM.code,
            user_type=UserTypeEnum.ADMIN.code,
            channels=[NotificationChannelEnum.MAIL.code],
            mail_account_id=801,
        )
        await mail_handler.send(
            admin_mail_notice,
            [NotificationRecipient(id=100, email="secret-admin@example.test")],
        )

        sms_handler = SmsNotificationHandler()
        sms_handler.sms_send_service = SimpleNamespace(
            prepare_sms_delivery=AsyncMock(return_value=SimpleNamespace()),
            send_prepared_single_sms=AsyncMock(
                side_effect=[
                    RuntimeError("SQL params mobile=13874295678"),
                    ServiceException(ErrorCodeConstants.SMS_SEND_MOBILE_INVALID),
                ]
            ),
        )
        sms_notice = NoticeDO(
            id=913,
            title="会员短信测试",
            content="测试",
            type=NoticeTypeEnum.SYSTEM.code,
            user_type=UserTypeEnum.MEMBER.code,
            channels=[NotificationChannelEnum.SMS.code],
            sms_template_code="tpl_enabled",
        )
        await sms_handler.send(
            sms_notice,
            [
                NotificationRecipient(id=201, mobile="13874295678"),
                NotificationRecipient(id=202, mobile="13800000000"),
            ],
        )
    finally:
        logger.remove(sink_id)

    combined = "\n".join(records)
    assert "StopIteration" not in combined
    assert "secret-member@example.test" not in combined
    assert "secret-admin@example.test" not in combined
    assert "13874295678" not in combined
    assert "SQL params" not in combined
    assert "RuntimeError" in combined
    assert str(ErrorCodeConstants.MAIL_TEMPLATE_DISABLED.code) in combined
    assert str(ErrorCodeConstants.SMS_SEND_MOBILE_INVALID.code) in combined
    mail_handler.mail_send_service.send_multiple_mail_from_account.assert_not_awaited()


@pytest.mark.asyncio
async def test_sms_handler_populates_failure_reasons_when_send_fails():
    """短信投递失败且无跳过收件人时，failure_reasons 必须包含失败原因。"""
    sms_handler = SmsNotificationHandler()
    sms_handler.sms_send_service = SimpleNamespace(
        prepare_sms_delivery=AsyncMock(return_value=SimpleNamespace()),
        send_prepared_single_sms=AsyncMock(side_effect=RuntimeError("broker down")),
    )
    sms_notice = NoticeDO(
        id=914,
        title="短信失败原因测试",
        content="测试",
        type=NoticeTypeEnum.SYSTEM.code,
        user_type=UserTypeEnum.MEMBER.code,
        channels=[NotificationChannelEnum.SMS.code],
        sms_template_code="tpl_enabled",
    )
    result = await sms_handler.send(
        sms_notice,
        [NotificationRecipient(id=201, mobile="13800000201")],
    )
    assert result.failed_user_ids == {201}
    assert result.skipped_user_ids == set()
    assert result.failure_reasons == ["短信 MQ 投递失败"]


@pytest.mark.asyncio(loop_scope="module")
async def test_notice_save_req_vo_only_allows_admin_and_member_user_types(notification_push_env):
    """通知保存请求仅允许会员和管理员两类用户，拒绝客户端等其他用户类型。"""
    base_payload = {
        "title": "受控用户类型通知",
        "type": NoticeTypeEnum.SYSTEM.code,
        "channels": [NotificationChannelEnum.INTERNAL.code],
        "content": "<p>正文</p>",
        "publisher": "运营",
        "status": StatusEnum.ENABLE.code,
    }
    member_vo = NoticeSaveReqVO.model_validate(
        {**base_payload, "userType": UserTypeEnum.MEMBER.code}
    )
    admin_vo = NoticeSaveReqVO.model_validate({**base_payload, "userType": UserTypeEnum.ADMIN.code})
    assert member_vo.user_type == UserTypeEnum.MEMBER.code
    assert admin_vo.user_type == UserTypeEnum.ADMIN.code

    with pytest.raises(ValidationError) as exc_info:
        NoticeSaveReqVO.model_validate({**base_payload, "userType": UserTypeEnum.CLIENT.code})
    errors = exc_info.value.errors()
    assert len(errors) == 1
    assert errors[0]["loc"] == ("userType",)
    assert "用户类型仅支持会员和管理员" in errors[0]["msg"]

    resp = await notification_push_env.client.post(
        "/admin-api/system/notification/create",
        headers=_auth(notification_push_env.tokens["admin_all"]),
        json={**base_payload, "userType": UserTypeEnum.CLIENT.code},
    )
    body = resp.json()
    assert body["code"] == 422, body
    assert any(
        field["field"] == "userType" and "用户类型仅支持会员和管理员" in field["message"]
        for field in body["error"]["fields"]
    ), body

    update_resp = await notification_push_env.client.put(
        "/admin-api/system/notification/update",
        headers=_auth(notification_push_env.tokens["admin_all"]),
        json={**base_payload, "id": "901", "userType": UserTypeEnum.CLIENT.code},
    )
    update_body = update_resp.json()
    assert update_body["code"] == 422, update_body
