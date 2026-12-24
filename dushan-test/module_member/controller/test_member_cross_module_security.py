from __future__ import annotations

import base64
from datetime import UTC, datetime, timedelta
from types import SimpleNamespace
from unittest.mock import AsyncMock
from urllib.parse import urlsplit
from uuid import uuid4

import pytest
import pytest_asyncio
import yaml
from fastapi import FastAPI, Request
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse
from fastapi.routing import APIRoute
from httpx import ASGITransport, AsyncClient
from sqlalchemy import event, insert

from fixtures.config_factory import ConfigFactory
from framework.common.enums import BuiltinTypeEnum, StatusEnum, UserTypeEnum
from framework.common.exception import (
    GlobalErrorCodeConstants,
    IllegalArgumentException,
    ServiceException,
)
from framework.starter_data_permission.public import DataScope
from framework.starter_database.public import SessionProvider
from framework.starter_protection.public import ProtectionErrorCodes, ProtectionException
from framework.starter_security.core.opaque_token import OpaqueToken
from framework.starter_security.core.security_service import SecurityService
from framework.starter_security.definitions.constants.security_error_codes import (
    SecurityErrorCodes,
)
from framework.starter_security.definitions.enums.security_realm import SecurityRealm
from framework.starter_security.exception.security_exception import SecurityException
from framework.starter_security.integration.security_access import SecurityAccess
from framework.starter_security.spi.public_request_context_provider import (
    PublicRequestContextProvider,
)
from framework.starter_security.spi.request_access_provider import RequestAccessProvider
from framework.starter_web.middleware.request_context_middleware import RequestContextMiddleware
from framework.starter_web.public import RoutePolicy
from framework.starter_web.routing.route_registrar import RouteRegistrar
from framework.starter_web.routing.router_registration import RouterRegistration
from module_infra.dal.dataobject.file.file_config_do import FileConfigDO
from module_infra.dal.dataobject.file.file_content_do import FileContentDO
from module_infra.dal.dataobject.file.file_do import FileDO
from module_infra.definitions.constants.error_code_constants import (
    ErrorCodeConstants as InfraErrorCodeConstants,
)
from module_infra.definitions.enums.file.file_upload_usage_enum import FileUploadUsageEnum
from module_infra.definitions.enums.file.file_visibility_enum import FileVisibilityEnum
from module_infra.framework.file.core.client.file_client_factory import FileClientFactory
from module_infra.framework.file.core.enums.file_storage_enum import FileStorageEnum
from module_infra.router import routers as infra_routers
from module_member.dal.dataobject.level.member_level_do import MemberLevelDO
from module_member.dal.dataobject.segment.member_segment_do import MemberSegmentDO
from module_member.dal.dataobject.user.member_user_do import MemberUserDO
from module_member.definitions.constants.error_code_constants import (
    ErrorCodeConstants as MemberErrorCodeConstants,
)
from module_member.router import routers as member_routers
from module_system.dal.cache.oauth2.oauth2_access_token_redis_dao import (
    OAuth2AccessTokenRedisDAO,
)
from module_system.dal.dataobject.announcement.announcement_do import AnnouncementDO
from module_system.dal.dataobject.dept.dept_do import DeptDO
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
from module_system.dal.dataobject.user.admin_user_do import AdminUserDO
from module_system.definitions.constants.error_code_constants import (
    ErrorCodeConstants as SystemErrorCodeConstants,
)
from module_system.definitions.enums.announcement.announcement_category_enum import (
    AnnouncementCategoryEnum,
)
from module_system.definitions.enums.announcement.announcement_status_enum import (
    AnnouncementStatusEnum,
)
from module_system.definitions.enums.announcement.announcement_visible_scope_enum import (
    AnnouncementVisibleScopeEnum,
)
from module_system.definitions.enums.notification.notice_type_enum import NoticeTypeEnum
from module_system.definitions.enums.notification.notification_channel_enum import (
    NotificationChannelEnum,
)
from module_system.router import routers as system_routers
from server.bootstrap.bootstrap_step_spec import APP_BOOTSTRAP_STEPS
from server.starter_server import StarterServer

pytestmark = pytest.mark.unit

PNG_BYTES = base64.b64decode(
    "iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAQAAAC1HAwCAAAAC0lEQVR42mP8/x8AAwMCAO+jRZkAAAAASUVORK5CYII="
)
DESKBASE_UA = "DushanDeskBase/0.2.0 (Windows NT 10.0; Win64; x64)"
CHROME_UA = (
    "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
    "(KHTML, like Gecko) Chrome/131.0.0.0 Safari/537.36"
)


def _utc_now() -> datetime:
    return datetime.now(UTC).replace(tzinfo=None)


@pytest_asyncio.fixture(scope="module", loop_scope="module")
async def cross_module_env(tmp_path_factory):
    """装配真实 framework/system/infra/member 路由、安全校验、数据权限与会话策略。"""
    tmp_path = tmp_path_factory.mktemp("member-cross-module-security")
    db_file = (tmp_path / "cross_module_security.db").as_posix()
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
        snowflake_machine_id=956,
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
        NoticeMessageDO,
        AnnouncementDO,
        FileConfigDO,
        FileDO,
        FileContentDO,
        MemberLevelDO,
        MemberSegmentDO,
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
            file_client_factory = container.get(FileClientFactory)
            token_cache_dao = container.get(OAuth2AccessTokenRedisDAO)
            orig_cache_delete_many = token_cache_dao.delete_many
            token_cache_dao.delete_many = AsyncMock(return_value=0)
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
                        lambda sync_conn: MemberUserDO.metadata.create_all(
                            sync_conn, tables=[cls.__table__ for cls in do_models]
                        )
                    )
                    await conn.execute(
                        insert(AuthorizationRevisionDO).values(
                            id=1, revision=1, create_time=now, update_time=now, deleted=False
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
                                    "id": 5001,
                                    "name": "会员查询",
                                    "permission": "member:user:query",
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
                                    "id": 5002,
                                    "name": "通知推送",
                                    "permission": "system:notification:send",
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
                                    "id": 5003,
                                    "name": "公告查询",
                                    "permission": "system:announcement:query",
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
                                    "id": 5004,
                                    "name": "地区查询",
                                    "permission": "system:area:query",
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
                                    "username": "admin100",
                                    "password": "hashed-password",
                                    "nickname": "同号管理员",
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
                                    "username": "admin101",
                                    "password": "hashed-password",
                                    "nickname": "通知推送管理员",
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
                                    "username": "admin102",
                                    "password": "hashed-password",
                                    "nickname": "无权管理员",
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
                                    "name": "会员运营角色",
                                    "code": "member_operator",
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
                                    "name": "通知推送角色",
                                    "code": "notification_sender",
                                    "sort": 2,
                                    "data_scope": DataScope.ALL.code,
                                    "data_scope_dept_ids": [],
                                    "builtin": BuiltinTypeEnum.CUSTOM.code,
                                    "status": StatusEnum.ENABLE.code,
                                    "create_time": now,
                                    "update_time": now,
                                    "deleted": False,
                                },
                                {
                                    "id": 6003,
                                    "name": "仅地区查看角色",
                                    "code": "area_viewer",
                                    "sort": 3,
                                    "data_scope": DataScope.ALL.code,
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
                                    "menu_id": 5001,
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
                                    "role_id": 6003,
                                    "menu_id": 5004,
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
                                {
                                    "id": 6203,
                                    "user_id": 102,
                                    "role_id": 6003,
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
                                    "id": 100,
                                    "mobile": "13800138100",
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
                                    "id": 200,
                                    "mobile": "13800138200",
                                    "nickname": "会员乙",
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
                                    "id": 300,
                                    "mobile": "13800138300",
                                    "nickname": "会员丙",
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
                        insert(FileConfigDO).values(
                            [
                                {
                                    "id": 701,
                                    "name": "DB主配置",
                                    "storage": FileStorageEnum.DB.code,
                                    "status": StatusEnum.ENABLE.code,
                                    "master": True,
                                    "config": {"domain": "https://files.example.test"},
                                    "create_time": now,
                                    "update_time": now,
                                    "deleted": False,
                                },
                            ]
                        )
                    )
                    await conn.execute(
                        insert(FileContentDO).values(
                            {
                                "id": 7101,
                                "config_id": 701,
                                "path": "private/secret.png",
                                "content": PNG_BYTES,
                                "create_time": now,
                                "update_time": now,
                                "deleted": False,
                            }
                        )
                    )
                    await conn.execute(
                        insert(FileDO).values(
                            {
                                "id": 7201,
                                "config_id": 701,
                                "name": "secret.png",
                                "original_name": "secret.png",
                                "path": "secret.png",
                                "storage_path": "private/secret.png",
                                "url": "/admin-api/infra/file/private/701/private/secret.png",
                                "visibility": FileVisibilityEnum.PRIVATE.code,
                                "type": "image/png",
                                "size": len(PNG_BYTES),
                                "create_time": now,
                                "update_time": now,
                                "deleted": False,
                            }
                        )
                    )
                    await conn.execute(
                        insert(AnnouncementDO).values(
                            [
                                {
                                    "id": 4101,
                                    "title": "全员维护公告",
                                    "content": "<p>全员维护通知</p>",
                                    "status": AnnouncementStatusEnum.PUBLISHED.code,
                                    "is_top": False,
                                    "sort": 2,
                                    "category": AnnouncementCategoryEnum.SYSTEM_MAINTENANCE.code,
                                    "visible_scope": AnnouncementVisibleScopeEnum.ALL.code,
                                    "publish_time": now - timedelta(hours=1),
                                    "expire_time": now + timedelta(days=1),
                                    "publisher": "运营团队",
                                    "create_time": now,
                                    "update_time": now,
                                    "deleted": False,
                                },
                                {
                                    "id": 4102,
                                    "title": "会员专属公告",
                                    "content": "<p>仅会员可见内容</p>",
                                    "status": AnnouncementStatusEnum.PUBLISHED.code,
                                    "is_top": True,
                                    "sort": 1,
                                    "category": AnnouncementCategoryEnum.FEATURE_RELEASE.code,
                                    "visible_scope": AnnouncementVisibleScopeEnum.MEMBER.code,
                                    "publish_time": now - timedelta(hours=1),
                                    "expire_time": None,
                                    "publisher": "会员中心",
                                    "create_time": now,
                                    "update_time": now,
                                    "deleted": False,
                                },
                                {
                                    "id": 4103,
                                    "title": "后台内部公告",
                                    "content": "<p>仅管理员可见内容</p>",
                                    "status": AnnouncementStatusEnum.PUBLISHED.code,
                                    "is_top": True,
                                    "sort": 0,
                                    "category": AnnouncementCategoryEnum.SYSTEM_MAINTENANCE.code,
                                    "visible_scope": AnnouncementVisibleScopeEnum.ADMIN.code,
                                    "publish_time": now - timedelta(hours=1),
                                    "expire_time": now + timedelta(days=1),
                                    "publisher": "内控",
                                    "create_time": now,
                                    "update_time": now,
                                    "deleted": False,
                                },
                                {
                                    "id": 4104,
                                    "title": "草稿公告",
                                    "content": "<p>草稿内容</p>",
                                    "status": AnnouncementStatusEnum.DRAFT.code,
                                    "is_top": False,
                                    "sort": 3,
                                    "category": AnnouncementCategoryEnum.SYSTEM_MAINTENANCE.code,
                                    "visible_scope": AnnouncementVisibleScopeEnum.ALL.code,
                                    "publish_time": None,
                                    "expire_time": now + timedelta(days=1),
                                    "publisher": "运营团队",
                                    "create_time": now,
                                    "update_time": now,
                                    "deleted": False,
                                },
                                {
                                    "id": 4105,
                                    "title": "已过期公告",
                                    "content": "<p>已过期内容</p>",
                                    "status": AnnouncementStatusEnum.PUBLISHED.code,
                                    "is_top": False,
                                    "sort": 4,
                                    "category": AnnouncementCategoryEnum.SYSTEM_MAINTENANCE.code,
                                    "visible_scope": AnnouncementVisibleScopeEnum.ALL.code,
                                    "publish_time": now - timedelta(days=2),
                                    "expire_time": now - timedelta(seconds=1),
                                    "publisher": "运营团队",
                                    "create_time": now,
                                    "update_time": now,
                                    "deleted": False,
                                },
                            ]
                        )
                    )

                async def _seed_token(
                    *,
                    token_id: int,
                    user_id: int,
                    user_type: int,
                    raw_token: str,
                    user_agent: str,
                    ipaddr: str,
                    login_location: str,
                ) -> None:
                    domain = "member" if user_type == UserTypeEnum.MEMBER.code else "admin"
                    client_id = "member" if user_type == UserTypeEnum.MEMBER.code else "default"
                    db_entry = session_provider._transactions.registry.acquire(readonly=False)
                    try:
                        async with db_entry.engine.begin() as conn:
                            await conn.execute(
                                insert(OAuth2AccessTokenDO).values(
                                    id=token_id,
                                    application_id=app_id,
                                    domain=domain,
                                    token_digest=OpaqueToken.digest(raw_token),
                                    family_id=f"fam-{token_id}",
                                    user_id=user_id,
                                    user_type=user_type,
                                    user_info={
                                        "user_agent": user_agent,
                                        "ipaddr": ipaddr,
                                        "login_location": login_location,
                                    },
                                    client_id=client_id,
                                    scopes=[],
                                    credential_revision=1,
                                    revoked=False,
                                    expires_time=expires,
                                    create_time=now,
                                    update_time=now,
                                    deleted=False,
                                )
                            )
                    finally:
                        db_entry.release()

                async def _seed_message(
                    *,
                    message_id: int,
                    user_id: int,
                    user_type: int,
                    title: str,
                    publisher_info: dict | None = None,
                ) -> None:
                    db_entry = session_provider._transactions.registry.acquire(readonly=False)
                    try:
                        async with db_entry.engine.begin() as conn:
                            await conn.execute(
                                insert(NoticeMessageDO).values(
                                    id=message_id,
                                    user_id=user_id,
                                    user_type=user_type,
                                    notice_id=9000 + message_id,
                                    notice_title=title,
                                    notice_content=f"<p>{title}</p>",
                                    notice_type=NoticeTypeEnum.SYSTEM.code,
                                    publisher_info=publisher_info,
                                    sent_channels=[NotificationChannelEnum.INTERNAL.code],
                                    read_status=False,
                                    read_time=None,
                                    create_time=now,
                                    update_time=now,
                                    deleted=False,
                                )
                            )
                    finally:
                        db_entry.release()

                tokens = {
                    "member_a_desk": "M-A-DESK-" + "a" * 30,
                    "member_a_chrome": "M-A-CHRM-" + "b" * 30,
                    "member_b_desk": "M-B-DESK-" + "c" * 30,
                    "member_c_desk": "M-C-DESK-" + "d" * 30,
                    "admin_100": "A-100-" + "e" * 32,
                    "admin_notify": "A-101-" + "f" * 32,
                    "admin_noperm": "A-102-" + "g" * 32,
                }
                token_ids = {
                    "member_a_desk": 8101,
                    "member_a_chrome": 8102,
                    "member_b_desk": 8103,
                    "member_c_desk": 8201,
                    "admin_100": 8301,
                    "admin_notify": 8302,
                    "admin_noperm": 8303,
                }

                await _seed_token(
                    token_id=token_ids["member_a_desk"],
                    user_id=100,
                    user_type=UserTypeEnum.MEMBER.code,
                    raw_token=tokens["member_a_desk"],
                    user_agent=DESKBASE_UA,
                    ipaddr="10.0.1.1",
                    login_location="北京",
                )
                await _seed_token(
                    token_id=token_ids["member_a_chrome"],
                    user_id=100,
                    user_type=UserTypeEnum.MEMBER.code,
                    raw_token=tokens["member_a_chrome"],
                    user_agent=CHROME_UA,
                    ipaddr="10.0.1.2",
                    login_location="上海",
                )
                await _seed_token(
                    token_id=token_ids["member_b_desk"],
                    user_id=200,
                    user_type=UserTypeEnum.MEMBER.code,
                    raw_token=tokens["member_b_desk"],
                    user_agent=DESKBASE_UA,
                    ipaddr="10.0.1.3",
                    login_location="深圳",
                )
                await _seed_token(
                    token_id=token_ids["member_c_desk"],
                    user_id=300,
                    user_type=UserTypeEnum.MEMBER.code,
                    raw_token=tokens["member_c_desk"],
                    user_agent=DESKBASE_UA,
                    ipaddr="10.0.2.1",
                    login_location="成都",
                )
                await _seed_token(
                    token_id=token_ids["admin_100"],
                    user_id=100,
                    user_type=UserTypeEnum.ADMIN.code,
                    raw_token=tokens["admin_100"],
                    user_agent=CHROME_UA,
                    ipaddr="10.0.1.10",
                    login_location="杭州",
                )
                await _seed_token(
                    token_id=token_ids["admin_notify"],
                    user_id=101,
                    user_type=UserTypeEnum.ADMIN.code,
                    raw_token=tokens["admin_notify"],
                    user_agent=CHROME_UA,
                    ipaddr="10.0.1.11",
                    login_location="南京",
                )
                await _seed_token(
                    token_id=token_ids["admin_noperm"],
                    user_id=102,
                    user_type=UserTypeEnum.ADMIN.code,
                    raw_token=tokens["admin_noperm"],
                    user_agent=CHROME_UA,
                    ipaddr="10.0.1.12",
                    login_location="武汉",
                )

                await _seed_message(
                    message_id=3101,
                    user_id=100,
                    user_type=UserTypeEnum.MEMBER.code,
                    title="会员甲站内信一",
                    publisher_info={
                        "id": 100,
                        "username": "admin100",
                        "nickname": "平台客服",
                        "avatar": "/kf.png",
                        "dept_id": "88",
                    },
                )
                await _seed_message(
                    message_id=3102,
                    user_id=100,
                    user_type=UserTypeEnum.MEMBER.code,
                    title="会员甲站内信二",
                )
                await _seed_message(
                    message_id=3103,
                    user_id=200,
                    user_type=UserTypeEnum.MEMBER.code,
                    title="会员乙站内信",
                )
                await _seed_message(
                    message_id=3104,
                    user_id=100,
                    user_type=UserTypeEnum.ADMIN.code,
                    title="同号管理员专属内部消息",
                )
                await _seed_message(
                    message_id=3201,
                    user_id=300,
                    user_type=UserTypeEnum.MEMBER.code,
                    title="会员丙站内信",
                )

            finally:
                entry.release()

            http_app = FastAPI()
            http_app.state.security = security
            http_app.state.application_context = application
            http_app.state.protection = SimpleNamespace(
                rate_limiter=SimpleNamespace(
                    acquire=AsyncMock(return_value=SimpleNamespace(allowed=True, retry_after=0))
                )
            )
            http_app.state.web_trusted_proxies = ()
            http_app.state.web_logging_owner = None

            @http_app.exception_handler(SecurityException)
            async def _handle_security(_request: Request, exc: SecurityException):
                status_code = 403 if exc.error_code is SecurityErrorCodes.DENIED else 401
                return JSONResponse(
                    status_code=status_code,
                    content={
                        "code": exc.error_code.code,
                        "message": exc.msg,
                        "data": None,
                        "error": None,
                    },
                )

            @http_app.exception_handler(ProtectionException)
            async def _handle_protection(_request: Request, exc: ProtectionException):
                status_code = 429 if exc.error_code is ProtectionErrorCodes.RATE_LIMITED else 503
                return JSONResponse(
                    status_code=status_code,
                    content={
                        "code": exc.error_code.code,
                        "message": exc.msg,
                        "data": None,
                        "error": None,
                    },
                )

            @http_app.exception_handler(ServiceException)
            async def _handle_service(_request: Request, exc: ServiceException):
                status_code = 403 if exc.error_code is GlobalErrorCodeConstants.DEMO_DENY else 200
                return JSONResponse(
                    status_code=status_code,
                    content={
                        "code": exc.error_code.code,
                        "message": exc.msg,
                        "data": None,
                        "error": None,
                    },
                )

            @http_app.exception_handler(IllegalArgumentException)
            async def _handle_illegal(_request: Request, exc: IllegalArgumentException):
                return JSONResponse(
                    status_code=400,
                    content={
                        "code": exc.error_code.code,
                        "message": exc.msg,
                        "data": None,
                        "error": None,
                    },
                )

            @http_app.exception_handler(RequestValidationError)
            async def _handle_validation(_request: Request, exc: RequestValidationError):
                return JSONResponse(
                    status_code=422,
                    content={
                        "code": 422,
                        "errors": [
                            {
                                "loc": list(item["loc"]),
                                "msg": item["msg"],
                                "type": item["type"],
                            }
                            for item in exc.errors()
                        ],
                    },
                )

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
            for router in (*system_routers, *infra_routers, *member_routers):
                registrar.include(RouterRegistration(router=router))
            registrar.seal()

            try:
                yield SimpleNamespace(
                    app=http_app,
                    tokens=tokens,
                    token_ids=token_ids,
                    seed_token=_seed_token,
                    seed_message=_seed_message,
                )
            finally:
                token_cache_dao.delete_many = orig_cache_delete_many
                await file_client_factory.close_all_clients()


def _bearer(token: str) -> dict[str, str]:
    return {"Authorization": f"Bearer {token}"}


@pytest.mark.asyncio(loop_scope="module")
async def test_cross_module_thirteen_endpoints_registered_with_expected_policies(cross_module_env):
    """确认 system/infra/member 汇总装配后全部 13 条跨模块路由策略与单标签约束完整。"""
    app = cross_module_env.app
    route_policies: dict[tuple[str, str], RoutePolicy] = {}
    for route in app.routes:
        if not isinstance(route, APIRoute):
            continue
        policy = getattr(route.endpoint, RoutePolicy.ATTRIBUTE, None)
        if policy is None:
            continue
        for method in route.methods - {"HEAD", "OPTIONS"}:
            route_policies[(method, route.path)] = policy

    expected_member_policy = RoutePolicy(domain="member", realm=SecurityRealm.ACCOUNT)
    expected_selector_policy = RoutePolicy(
        permissions=("member:user:query", "system:notification:send"),
        permission_mode="any",
        realm=SecurityRealm.ACCOUNT,
    )
    expected_routes = {
        ("GET", "/app-api/system/notification/message/my-page"): expected_member_policy,
        ("GET", "/app-api/system/notification/message/get"): expected_member_policy,
        ("GET", "/app-api/system/notification/message/get-unread-count"): expected_member_policy,
        ("PUT", "/app-api/system/notification/message/update-read"): expected_member_policy,
        ("PUT", "/app-api/system/notification/message/update-all-read"): expected_member_policy,
        ("GET", "/app-api/system/announcement/page"): expected_member_policy,
        ("GET", "/app-api/system/announcement/get"): expected_member_policy,
        ("GET", "/app-api/member/user/online-devices"): expected_member_policy,
        ("DELETE", "/app-api/member/user/online-devices/{tokenId}"): expected_member_policy,
        ("POST", "/app-api/infra/file/avatar-upload"): expected_member_policy,
        ("GET", "/admin-api/infra/file/{config_id}/get/{path:path}"): RoutePolicy.public(),
        ("GET", "/admin-api/member/user/simple-page"): expected_selector_policy,
        ("GET", "/admin-api/member/user/simple-list-by-ids"): expected_selector_policy,
    }
    assert len(expected_routes) == 13
    assert not any(
        method == "GET" and path.startswith("/app-api/infra/file/")
        for method, path in route_policies
    )
    for key, expected_policy in expected_routes.items():
        assert key in route_policies, f"缺少跨模块路由：{key}"
        assert route_policies[key] == expected_policy, key

    openapi_paths = app.openapi()["paths"]
    for method, route_path in expected_routes:
        openapi_path = route_path.replace("{path:path}", "{path}")
        operation = openapi_paths[openapi_path][method.lower()]
        assert len(operation["tags"]) == 1, (method, openapi_path)


@pytest.mark.asyncio(loop_scope="module")
async def test_member_inbox_and_device_horizontal_and_same_id_admin_isolation(cross_module_env):
    """会员读/标他人与同 ID 管理员站内信被拒；下线他人与同 ID 管理员设备被拒。"""
    member_a_headers = _bearer(cross_module_env.tokens["member_a_desk"])
    member_b_headers = _bearer(cross_module_env.tokens["member_b_desk"])
    admin_100_headers = _bearer(cross_module_env.tokens["admin_100"])

    await cross_module_env.seed_message(
        message_id=3301,
        user_id=100,
        user_type=UserTypeEnum.MEMBER.code,
        title="横向隔离测试会员甲消息",
    )
    await cross_module_env.seed_message(
        message_id=3302,
        user_id=100,
        user_type=UserTypeEnum.ADMIN.code,
        title="横向隔离测试同号管理员消息",
    )

    async with AsyncClient(
        transport=ASGITransport(app=cross_module_env.app), base_url="http://testserver"
    ) as client:
        # 会员 B 读取会员 A 的站内信 -> NOTICE_MESSAGE_NOT_FOUND
        other_get = await client.get(
            "/app-api/system/notification/message/get",
            params={"id": "3301"},
            headers=member_b_headers,
        )
        assert other_get.status_code == 200
        assert other_get.json()["code"] == SystemErrorCodeConstants.NOTICE_MESSAGE_NOT_FOUND.code

        # 会员 A（id=100）读取同 ID 管理员（id=100, user_type=2）消息 -> NOTICE_MESSAGE_NOT_FOUND
        same_id_admin_get = await client.get(
            "/app-api/system/notification/message/get",
            params={"id": "3302"},
            headers=member_a_headers,
        )
        assert same_id_admin_get.status_code == 200
        assert (
            same_id_admin_get.json()["code"]
            == SystemErrorCodeConstants.NOTICE_MESSAGE_NOT_FOUND.code
        )

        # 会员 B 试图标记会员 A 消息已读 -> 静默忽略，会员 A 消息仍未读
        other_mark = await client.put(
            "/app-api/system/notification/message/update-read",
            json={"ids": ["3301"]},
            headers=member_b_headers,
        )
        assert other_mark.status_code == 200
        assert other_mark.json()["code"] == 0

        member_a_check = await client.get(
            "/app-api/system/notification/message/get",
            params={"id": "3301"},
            headers=member_a_headers,
        )
        assert member_a_check.status_code == 200
        assert member_a_check.json()["code"] == 0
        assert member_a_check.json()["data"]["readStatus"] is False
        assert member_a_check.json()["data"]["readTime"] is None

        # 会员 A（id=100）试图用 update-read 标记同 ID 管理员消息已读 -> 管理员消息仍未读
        same_id_admin_mark = await client.put(
            "/app-api/system/notification/message/update-read",
            json={"ids": ["3302"]},
            headers=member_a_headers,
        )
        assert same_id_admin_mark.status_code == 200
        assert same_id_admin_mark.json()["code"] == 0

        admin_check = await client.get(
            "/admin-api/system/notification/message/get-my",
            params={"id": "3302"},
            headers=admin_100_headers,
        )
        assert admin_check.status_code == 200
        assert admin_check.json()["code"] == 0
        assert admin_check.json()["data"]["readStatus"] is False
        assert admin_check.json()["data"]["readTime"] is None

        # 会员 B 下线会员 A 设备 -> USER_KICKOUT_DEVICE_NOT_OWNER，会员 A 令牌仍可用
        kick_other = await client.delete(
            f"/app-api/member/user/online-devices/{cross_module_env.token_ids['member_a_desk']}",
            headers=member_b_headers,
        )
        assert kick_other.status_code == 200
        assert (
            kick_other.json()["code"] == SystemErrorCodeConstants.USER_KICKOUT_DEVICE_NOT_OWNER.code
        )
        member_a_alive = await client.get("/app-api/member/user/get", headers=member_a_headers)
        assert member_a_alive.status_code == 200
        assert member_a_alive.json()["code"] == 0

        # 会员 A（id=100）下线同 ID 管理员令牌 -> USER_KICKOUT_DEVICE_NOT_OWNER，管理员令牌仍可用
        kick_same_id_admin = await client.delete(
            f"/app-api/member/user/online-devices/{cross_module_env.token_ids['admin_100']}",
            headers=member_a_headers,
        )
        assert kick_same_id_admin.status_code == 200
        assert (
            kick_same_id_admin.json()["code"]
            == SystemErrorCodeConstants.USER_KICKOUT_DEVICE_NOT_OWNER.code
        )
        admin_alive = await client.get(
            "/admin-api/member/user/simple-page",
            params={"page": 1, "pageSize": 10},
            headers=admin_100_headers,
        )
        assert admin_alive.status_code == 200
        assert admin_alive.json()["code"] == 0

        # 下线不存在的 tokenId -> USER_KICKOUT_DEVICE_NOT_OWNER
        kick_missing = await client.delete(
            "/app-api/member/user/online-devices/999999999",
            headers=member_a_headers,
        )
        assert kick_missing.status_code == 200
        assert (
            kick_missing.json()["code"]
            == SystemErrorCodeConstants.USER_KICKOUT_DEVICE_NOT_OWNER.code
        )


@pytest.mark.asyncio(loop_scope="module")
async def test_cross_domain_tokens_rejected_with_401_across_all_protected_endpoints(
    cross_module_env,
):
    """管理员令牌调全部 10 个需登录会员接口返 401；会员令牌调管理端接口返 401。"""
    admin_headers = _bearer(cross_module_env.tokens["admin_100"])
    member_headers = _bearer(cross_module_env.tokens["member_a_desk"])

    async with AsyncClient(
        transport=ASGITransport(app=cross_module_env.app), base_url="http://testserver"
    ) as client:
        # 管理员令牌调全部 10 个需登录的会员接口，全部返回 HTTP 401 + INVALID
        member_requests = [
            ("GET", "/app-api/system/notification/message/my-page", {}),
            ("GET", "/app-api/system/notification/message/get", {"params": {"id": "3101"}}),
            ("GET", "/app-api/system/notification/message/get-unread-count", {}),
            (
                "PUT",
                "/app-api/system/notification/message/update-read",
                {"json": {"ids": ["3101"]}},
            ),
            ("PUT", "/app-api/system/notification/message/update-all-read", {}),
            ("GET", "/app-api/system/announcement/page", {}),
            ("GET", "/app-api/system/announcement/get", {"params": {"id": "4101"}}),
            ("GET", "/app-api/member/user/online-devices", {}),
            (
                "DELETE",
                f"/app-api/member/user/online-devices/{cross_module_env.token_ids['member_a_desk']}",
                {},
            ),
            (
                "POST",
                "/app-api/infra/file/avatar-upload",
                {"files": {"file": ("avatar.png", PNG_BYTES, "image/png")}},
            ),
        ]
        assert len(member_requests) == 10
        for method, path, kwargs in member_requests:
            resp = await client.request(method, path, headers=admin_headers, **kwargs)
            assert resp.status_code == 401, (method, path, resp.text)
            assert resp.json()["code"] == SecurityErrorCodes.INVALID.code, (method, path)

            anon_resp = await client.request(method, path, **kwargs)
            assert anon_resp.status_code == 401, ("anon", method, path, anon_resp.text)
            assert anon_resp.json()["code"] == SecurityErrorCodes.MISSING.code, (method, path)

        # 会员令牌调管理端接口（含 2 个选会员接口及 system/infra 管理接口），全部返回 HTTP 401
        admin_requests = [
            ("GET", "/admin-api/member/user/simple-page", {"params": {"page": 1, "pageSize": 10}}),
            (
                "GET",
                "/admin-api/member/user/simple-list-by-ids",
                {"params": [("ids", "100")]},
            ),
            ("GET", "/admin-api/system/notification/message/my-page", {}),
            ("GET", "/admin-api/system/announcement/page", {}),
            ("GET", "/admin-api/system/user/profile/online-devices", {}),
            (
                "POST",
                "/admin-api/infra/file/business-upload",
                {
                    "data": {"usage": FileUploadUsageEnum.AVATAR.code},
                    "files": {"file": ("avatar.png", PNG_BYTES, "image/png")},
                },
            ),
            ("GET", "/admin-api/infra/file/private/701/private/secret.png", {}),
        ]
        for method, path, kwargs in admin_requests:
            resp = await client.request(method, path, headers=member_headers, **kwargs)
            assert resp.status_code == 401, (method, path, resp.text)
            assert resp.json()["code"] == SecurityErrorCodes.INVALID.code, (method, path)


@pytest.mark.asyncio(loop_scope="module")
async def test_member_inbox_and_devices_are_personal_and_public_avatar_is_readable(
    cross_module_env,
):
    """站内信和设备仅本人可用，公告按可见范围查询，匿名读取仅限已登记的公开文件。"""
    a_headers = _bearer(cross_module_env.tokens["member_a_desk"])
    c_headers = _bearer(cross_module_env.tokens["member_c_desk"])

    await cross_module_env.seed_message(
        message_id=3401,
        user_id=100,
        user_type=UserTypeEnum.MEMBER.code,
        title="会员甲个人消息",
    )

    async with AsyncClient(
        transport=ASGITransport(app=cross_module_env.app), base_url="http://testserver"
    ) as client:
        # 会员 A 上传公开头像，读取路径使用实际配置和对象键
        upload = await client.post(
            "/app-api/infra/file/avatar-upload",
            headers=a_headers,
            files={"file": ("avatar.png", PNG_BYTES, "image/png")},
        )
        assert upload.status_code == 200
        assert upload.json()["code"] == 0
        avatar_path = urlsplit(upload.json()["data"]).path
        assert avatar_path.startswith("/admin-api/infra/file/701/get/usage/avatar/")
        storage_path = avatar_path.split("/get/", 1)[1]

        # 会员 C 不能查看或标记会员 A 的消息
        c_inbox_page = await client.get(
            "/app-api/system/notification/message/my-page",
            headers=c_headers,
        )
        assert c_inbox_page.status_code == 200
        c_msg_ids = {item["id"] for item in c_inbox_page.json()["data"]["items"]}
        assert "3201" in c_msg_ids
        assert "3401" not in c_msg_ids

        get_other_msg = await client.get(
            "/app-api/system/notification/message/get",
            params={"id": "3401"},
            headers=c_headers,
        )
        assert get_other_msg.status_code == 200
        assert (
            get_other_msg.json()["code"] == SystemErrorCodeConstants.NOTICE_MESSAGE_NOT_FOUND.code
        )

        mark_other_msg = await client.put(
            "/app-api/system/notification/message/update-read",
            json={"ids": ["3401"]},
            headers=c_headers,
        )
        assert mark_other_msg.status_code == 200
        msg_still_unread = await client.get(
            "/app-api/system/notification/message/get",
            params={"id": "3401"},
            headers=a_headers,
        )
        assert msg_still_unread.json()["data"]["readStatus"] is False

        # 会员可看全员和会员公告，不能访问管理端公告、草稿和已过期公告
        c_ann_page = await client.get(
            "/app-api/system/announcement/page",
            headers=c_headers,
        )
        assert c_ann_page.status_code == 200
        assert [item["id"] for item in c_ann_page.json()["data"]["items"]] == ["4102", "4101"]

        for hidden_id in ("4103", "4104", "4105"):
            cross_ann = await client.get(
                "/app-api/system/announcement/get",
                params={"id": hidden_id},
                headers=c_headers,
            )
            assert cross_ann.status_code == 200
            assert cross_ann.json()["code"] == SystemErrorCodeConstants.ANNOUNCEMENT_NOT_FOUND.code

        # 会员 C 仅见本人的设备，下线会员 A 的设备被拒且原令牌有效
        c_devices = await client.get(
            "/app-api/member/user/online-devices",
            headers=c_headers,
        )
        assert c_devices.status_code == 200
        assert [item["tokenId"] for item in c_devices.json()["data"]] == [
            str(cross_module_env.token_ids["member_c_desk"])
        ]

        cross_kick = await client.delete(
            f"/app-api/member/user/online-devices/{cross_module_env.token_ids['member_a_desk']}",
            headers=c_headers,
        )
        assert cross_kick.status_code == 200
        assert (
            cross_kick.json()["code"] == SystemErrorCodeConstants.USER_KICKOUT_DEVICE_NOT_OWNER.code
        )
        assert (await client.get("/app-api/member/user/get", headers=a_headers)).status_code == 200

        # 公开读拒绝已登记的私有图片、未登记对象和错误配置编号
        for forbidden_file_path in (
            "/admin-api/infra/file/701/get/private/secret.png",
            "/admin-api/infra/file/701/get/usage/avatar/missing.png",
            f"/admin-api/infra/file/702/get/{storage_path}",
        ):
            file_resp = await client.get(forbidden_file_path)
            assert file_resp.status_code == 200, forbidden_file_path
            assert file_resp.json()["code"] == InfraErrorCodeConstants.FILE_NOT_EXISTS.code

        public_read = await client.get(avatar_path)
        assert public_read.status_code == 200
        assert public_read.content == PNG_BYTES
        assert public_read.headers["content-type"].split(";")[0] == "image/png"
        assert public_read.headers["content-security-policy"] == "sandbox; default-src 'none'"
        assert public_read.headers["x-content-type-options"] == "nosniff"


@pytest.mark.asyncio(loop_scope="module")
async def test_all_thirteen_endpoints_positive_end_to_end(cross_module_env):
    """全部 13 个跨模块接口正例全链路贯通，证明安全矩阵并非依赖全拒通过。"""
    member_a_headers = _bearer(cross_module_env.tokens["member_a_desk"])
    admin_notify_headers = _bearer(cross_module_env.tokens["admin_notify"])
    admin_noperm_headers = _bearer(cross_module_env.tokens["admin_noperm"])

    # 为在线设备下线正例签发独立可吊销令牌，避免影响其他用例
    disposable_token = "M-A-TEMP-" + "z" * 30
    disposable_token_id = 8901
    await cross_module_env.seed_token(
        token_id=disposable_token_id,
        user_id=100,
        user_type=UserTypeEnum.MEMBER.code,
        raw_token=disposable_token,
        user_agent="Mozilla/5.0 (Macintosh; Intel Mac OS X 14_0) Safari/605.1.15",
        ipaddr="10.0.1.99",
        login_location="杭州",
    )

    async with AsyncClient(
        transport=ASGITransport(app=cross_module_env.app), base_url="http://testserver"
    ) as client:
        # 1-5) 会员站内信 5 接口正例
        inbox_page = await client.get(
            "/app-api/system/notification/message/my-page",
            params={"readStatus": "false"},
            headers=member_a_headers,
        )
        assert inbox_page.status_code == 200
        page_body = inbox_page.json()
        assert page_body["code"] == 0
        items_by_id = {item["id"]: item for item in page_body["data"]["items"]}
        assert {"3101", "3102"}.issubset(items_by_id)
        assert "3104" not in items_by_id
        assert items_by_id["3101"]["publisherInfo"] == {
            "nickname": "平台客服",
            "avatar": "/kf.png",
        }

        unread_before = (
            await client.get(
                "/app-api/system/notification/message/get-unread-count",
                headers=member_a_headers,
            )
        ).json()
        assert unread_before["code"] == 0
        assert unread_before["data"] >= 2

        inbox_detail = (
            await client.get(
                "/app-api/system/notification/message/get",
                params={"id": "3101"},
                headers=member_a_headers,
            )
        ).json()
        assert inbox_detail["code"] == 0
        assert inbox_detail["data"]["id"] == "3101"
        assert inbox_detail["data"]["publisherInfo"] == {
            "nickname": "平台客服",
            "avatar": "/kf.png",
        }

        mark_one = (
            await client.put(
                "/app-api/system/notification/message/update-read",
                json={"ids": ["3101"]},
                headers=member_a_headers,
            )
        ).json()
        assert mark_one["code"] == 0
        assert mark_one["data"] is True

        detail_after_read = (
            await client.get(
                "/app-api/system/notification/message/get",
                params={"id": "3101"},
                headers=member_a_headers,
            )
        ).json()
        assert detail_after_read["data"]["readStatus"] is True
        assert detail_after_read["data"]["readTime"] is not None

        mark_all = (
            await client.put(
                "/app-api/system/notification/message/update-all-read",
                headers=member_a_headers,
            )
        ).json()
        assert mark_all["code"] == 0
        assert mark_all["data"] is True

        unread_after = (
            await client.get(
                "/app-api/system/notification/message/get-unread-count",
                headers=member_a_headers,
            )
        ).json()
        assert unread_after["code"] == 0
        assert unread_after["data"] == 0

        # 同 ID 管理员消息不受会员 update-all-read 影响
        admin_msg_after = (
            await client.get(
                "/admin-api/system/notification/message/get-my",
                params={"id": "3104"},
                headers=_bearer(cross_module_env.tokens["admin_100"]),
            )
        ).json()
        assert admin_msg_after["code"] == 0
        assert admin_msg_after["data"]["readStatus"] is False

        # 6-7) 会员公告 2 接口正例（仅返已发布、未过期、含会员可见）
        ann_page = (
            await client.get("/app-api/system/announcement/page", headers=member_a_headers)
        ).json()
        assert ann_page["code"] == 0
        assert [item["id"] for item in ann_page["data"]["items"]] == ["4102", "4101"]

        ann_detail = (
            await client.get(
                "/app-api/system/announcement/get",
                params={"id": "4102"},
                headers=member_a_headers,
            )
        ).json()
        assert ann_detail["code"] == 0
        assert ann_detail["data"]["id"] == "4102"
        assert "visibleScope" not in ann_detail["data"]

        for hidden_id in ("4103", "4104", "4105"):
            hidden_resp = (
                await client.get(
                    "/app-api/system/announcement/get",
                    params={"id": hidden_id},
                    headers=member_a_headers,
                )
            ).json()
            assert hidden_resp["code"] == SystemErrorCodeConstants.ANNOUNCEMENT_NOT_FOUND.code

        # 8-9) 会员在线设备 2 接口正例
        devices_resp = (
            await client.get("/app-api/member/user/online-devices", headers=member_a_headers)
        ).json()
        assert devices_resp["code"] == 0
        device_token_ids = {item["tokenId"] for item in devices_resp["data"]}
        assert str(cross_module_env.token_ids["member_a_desk"]) in device_token_ids
        assert str(disposable_token_id) in device_token_ids
        assert any(item["isCurrent"] is True for item in devices_resp["data"])

        kick_self_other = (
            await client.delete(
                f"/app-api/member/user/online-devices/{disposable_token_id}",
                headers=member_a_headers,
            )
        ).json()
        assert kick_self_other["code"] == 0
        assert kick_self_other["data"] is True

        revoked_check = await client.get(
            "/app-api/member/user/get", headers=_bearer(disposable_token)
        )
        assert revoked_check.status_code == 401
        assert revoked_check.json()["code"] == SecurityErrorCodes.REVOKED.code

        # 10-11) 头像上传与公开读取 2 接口正例
        upload_resp = await client.post(
            "/app-api/infra/file/avatar-upload",
            headers=member_a_headers,
            files={"file": ("positive.png", PNG_BYTES, "image/png")},
        )
        assert upload_resp.status_code == 200
        assert upload_resp.json()["code"] == 0
        avatar_path = urlsplit(upload_resp.json()["data"]).path
        assert avatar_path.startswith("/admin-api/infra/file/701/get/usage/avatar/")

        public_get = await client.get(avatar_path)
        assert public_get.status_code == 200
        assert public_get.content == PNG_BYTES
        assert public_get.headers["content-security-policy"] == "sandbox; default-src 'none'"
        assert public_get.headers["x-content-type-options"] == "nosniff"

        # 12-13) 推送选会员 2 接口正例（持 system:notification:send 放行，无权管理员 403）
        simple_page = await client.get(
            "/admin-api/member/user/simple-page",
            params={"page": 1, "pageSize": 10, "keyword": "会员甲"},
            headers=admin_notify_headers,
        )
        assert simple_page.status_code == 200
        assert simple_page.json()["code"] == 0
        assert simple_page.json()["data"]["items"] == [
            {
                "id": "100",
                "nickname": "会员甲",
                "mobile": "138****8100",
                "status": StatusEnum.ENABLE.code,
            }
        ]

        simple_list = await client.get(
            "/admin-api/member/user/simple-list-by-ids",
            params=[("ids", "100"), ("ids", "200"), ("ids", "300")],
            headers=admin_notify_headers,
        )
        assert simple_list.status_code == 200
        assert simple_list.json()["code"] == 0
        assert {item["id"] for item in simple_list.json()["data"]} == {"100", "200", "300"}
        for item in simple_list.json()["data"]:
            assert set(item.keys()) == {"id", "nickname", "mobile", "status"}
            assert "****" in item["mobile"]

        for selector_path, selector_params in (
            ("/admin-api/member/user/simple-page", {"page": 1, "pageSize": 10}),
            ("/admin-api/member/user/simple-list-by-ids", [("ids", "100")]),
        ):
            denied = await client.get(
                selector_path, params=selector_params, headers=admin_noperm_headers
            )
            assert denied.status_code == 403
            assert denied.json()["code"] == SecurityErrorCodes.DENIED.code


@pytest.mark.asyncio(loop_scope="module")
async def test_member_app_profile_uses_registered_public_image_and_current_account(
    cross_module_env,
):
    """会员可复用已登记的公开图片，只能修改本人资料，也可清空头像。"""
    a_headers = _bearer(cross_module_env.tokens["member_a_desk"])
    c_headers = _bearer(cross_module_env.tokens["member_c_desk"])

    async with AsyncClient(
        transport=ASGITransport(app=cross_module_env.app), base_url="http://testserver"
    ) as client:
        upload = await client.post(
            "/app-api/infra/file/avatar-upload",
            headers=a_headers,
            files={"file": ("e2e-avatar.png", PNG_BYTES, "image/png")},
        )
        assert upload.status_code == 200 and upload.json()["code"] == 0
        avatar_url = upload.json()["data"]

        # 会员 A 将上传结果写回自己的资料
        ok_resp = await client.put(
            "/app-api/member/user/update",
            headers=a_headers,
            json={"avatar": avatar_url},
        )
        assert ok_resp.status_code == 200
        assert ok_resp.json()["code"] == 0

        profile = (await client.get("/app-api/member/user/get", headers=a_headers)).json()
        assert profile["data"]["avatar"] == avatar_url

        # 外链、私有文件和未登记的同源地址均被拒绝
        for bad_url in (
            "https://external.example.com/evil.png",
            "/admin-api/infra/file/private/701/private/secret.png",
            "https://files.example.test/admin-api/infra/file/701/get/usage/avatar/missing.png",
        ):
            bad_resp = await client.put(
                "/app-api/member/user/update",
                headers=a_headers,
                json={"avatar": bad_url},
            )
            assert bad_resp.status_code == 200
            assert bad_resp.json()["code"] == MemberErrorCodeConstants.USER_AVATAR_INVALID.code

        # 会员 C 可使用同一公开图片，但不能指定会员 A 的编号修改资料。
        other_update = await client.put(
            "/app-api/member/user/update",
            headers=c_headers,
            json={"id": "100", "nickname": "冒用身份", "avatar": ""},
        )
        assert other_update.status_code == 422
        assert any(error["loc"][-1] == "id" for error in other_update.json()["errors"])
        shared = await client.put(
            "/app-api/member/user/update",
            headers=c_headers,
            json={"avatar": avatar_url},
        )
        assert shared.status_code == 200 and shared.json()["code"] == 0
        unchanged = (await client.get("/app-api/member/user/get", headers=a_headers)).json()
        assert unchanged["data"]["nickname"] == profile["data"]["nickname"]
        assert unchanged["data"]["avatar"] == avatar_url

        # 清空头像 -> 放行
        clear_resp = await client.put(
            "/app-api/member/user/update",
            headers=a_headers,
            json={"avatar": ""},
        )
        assert clear_resp.status_code == 200
        assert clear_resp.json()["code"] == 0
        cleared = (await client.get("/app-api/member/user/get", headers=a_headers)).json()
        assert cleared["data"]["avatar"] is None
        other = (await client.get("/app-api/member/user/get", headers=c_headers)).json()
        assert other["data"]["id"] == "300"
        assert other["data"]["avatar"] == avatar_url
