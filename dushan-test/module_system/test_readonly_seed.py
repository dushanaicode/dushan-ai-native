import importlib.util
import logging
import os
import secrets
from contextlib import redirect_stderr, redirect_stdout
from functools import partial
from io import StringIO
from pathlib import Path
from unittest.mock import patch
from uuid import uuid4

import bcrypt
import pymysql
import pytest
import pytest_asyncio
import yaml
from httpx import ASGITransport, AsyncClient, BasicAuth
from redis import Redis

from fixtures.config_factory import ConfigFactory
from fixtures.database_fixtures import bind_application_database, owned_mysql_checkout
from fixtures.resource_ownership import owned_mysql_database, verify_live_redis
from framework.starter_cache.core.cache_key_resolver import CacheKeyResolver
from framework.starter_security.public import OpaqueToken, SecurityErrorCodes
from module_system.dal.dataobject.permission.menu_do import MenuDO
from module_system.service.permission.system_access_policy_service_impl import (
    SystemAccessPolicyServiceImpl,
)
from server.starter_server import StarterServer


def _check_readonly(matches: bool, step: str) -> None:
    if not matches:
        raise AssertionError(f"mysql step={step} code=MISMATCH")


def _read_client(connection, sql: str):
    __tracebackhide__ = True
    with redirect_stdout(StringIO()), redirect_stderr(StringIO()):
        try:
            with connection.cursor() as cursor:
                cursor.execute(sql)
                return cursor.fetchone()
        except pymysql.MySQLError:
            failure = AssertionError("mysql step=client-read code=DRIVER_ERROR")
    raise failure


@pytest.mark.asyncio(loop_scope="class")
class TestReadonlySeed:
    _CREDENTIALS_BY_DB: dict[str, dict[str, str]] = {}
    READ_ACTIONS = {"query", "list", "page", "preview", "get-monitor-info"}
    BLOCKED_PERMISSIONS = {
        "infra:config:query",
        "infra:data-source:query",
        "system:sms:log:query",
        "system:mail:log:query",
        "infra:cache:get-names",
    }

    @pytest.fixture(scope="class", params=["module_order", "docker_order"])
    @classmethod
    def readonly_database(cls, request):
        """在独立测试库实际执行全部结构及种子，并验证两种现行导入顺序。"""
        __tracebackhide__ = True
        root = Path(__file__).resolve().parents[2]
        if "DUSHAN_SYSTEM_RESOURCES" not in os.environ:
            pytest.skip("需要本轮独立 MySQL/Redis 资源清单 DUSHAN_SYSTEM_RESOURCES")
        sql_root = root / "dushan-backend/sql/mysql"
        sql_files = [
            *sorted((sql_root / "system").glob("*.sql")),
            *sorted((sql_root / "infra").glob("*.sql")),
            *sorted((sql_root / "member").glob("*.sql")),
            *sorted((sql_root / "crm").glob("*.sql")),
            *sorted((sql_root / "im").glob("*.sql")),
            *sorted((sql_root / "pay").glob("*.sql")),
            *sorted((sql_root / "product").glob("*.sql")),
        ]
        if request.param == "docker_order":
            sql_files = [
                *sorted(path for path in sql_files if path.name.startswith("00_")),
                *sorted(path for path in sql_files if not path.name.startswith("00_")),
            ]
        with owned_mysql_database(
            resource_value=os.environ["DUSHAN_SYSTEM_RESOURCES"],
            default_prefix="readonly_seed_",
            purpose="readonly_seed",
            sql_files=sql_files,
            include_redis_db=None,
        ) as (resources, name, connection):
            spec = importlib.util.spec_from_file_location(
                "docker_prepare_readonly_seed", root / "docker/prepare.py"
            )
            module = importlib.util.module_from_spec(spec)
            spec.loader.exec_module(module)
            prepare = module.Prepare

            admin_password = "Aa9!" + secrets.token_urlsafe(9)
            demo_password = "Bb8@" + secrets.token_urlsafe(9)
            dushan_password = "Cc7#" + secrets.token_urlsafe(9)
            admin_hash = bcrypt.hashpw(admin_password.encode(), bcrypt.gensalt(rounds=12)).decode()
            demo_hash = bcrypt.hashpw(demo_password.encode(), bcrypt.gensalt(rounds=12)).decode()
            dushan_hash = bcrypt.hashpw(
                dushan_password.encode(), bcrypt.gensalt(rounds=12)
            ).decode()
            default_secret = prepare.generate_client_secret()
            member_secret = prepare.generate_client_secret()
            failure = None
            try:
                with redirect_stdout(StringIO()), redirect_stderr(StringIO()):
                    prepare.apply_bootstrap(
                        connection,
                        dialect="mysql",
                        admin_password_hash=admin_hash,
                        default_client_secret=default_secret,
                        member_client_secret=member_secret,
                        origin="http://localhost:48080",
                    )
                    with connection.cursor() as cursor:
                        cursor.execute(
                            "UPDATE system_users SET must_change_password=0 "
                            "WHERE id=10100000010001 AND deleted=0"
                        )
                        assert cursor.rowcount == 1
                        cursor.execute(
                            "UPDATE system_users SET password=%s, must_change_password=0, status=1 "
                            "WHERE id=10100000010004 AND status=0 AND password='!UNINITIALIZED!' AND deleted=0",
                            (demo_hash,),
                        )
                        assert cursor.rowcount == 1
                        cursor.execute(
                            "UPDATE system_users SET password=%s, must_change_password=0, status=1 "
                            "WHERE id=10100000010002 AND status=0 AND password='!UNINITIALIZED!' AND deleted=0",
                            (dushan_hash,),
                        )
                        assert cursor.rowcount == 1
            except (module.BootstrapError, ValueError, pymysql.MySQLError):
                failure = AssertionError("mysql step=activate code=BOOTSTRAP_FAILED")
            if failure is not None:
                raise failure
            cls._CREDENTIALS_BY_DB[name] = {
                "admin_password": admin_password,
                "demo_password": demo_password,
                "dushan_password": dushan_password,
                "default_client_secret": default_secret,
                "member_client_secret": member_secret,
            }
            try:
                yield resources, name, connection, sql_files
            finally:
                cls._CREDENTIALS_BY_DB.pop(name, None)

    @pytest_asyncio.fixture(scope="class", loop_scope="class")
    @classmethod
    async def readonly_app(cls, readonly_database, tmp_path_factory):
        """启动真实鉴权应用，仅给缓存键增加随机前缀以隔离并行种子账号。"""
        resources, name, _, _ = readonly_database
        values = ConfigFactory.values()
        folder = tmp_path_factory.mktemp("readonly-config")
        values["modules"]["enabled"] = ["framework", "system", "infra", "member", "crm", "im"]
        values["server"]["reload"] = False
        values["log"].update(enable_file_overall=False, console_level="WARNING")
        models = values["config"]["models"]
        models["im"] = dict(ws_mode="direct", gateway_token=None, signing_secret=None)
        models["websocket"].update(
            enabled=True, transport="local", allowed_origins=["http://testserver"]
        )
        models["database"].update(
            enabled=True,
            health_check_enabled=False,
            id_strategy="snowflake",
            snowflake_machine_id=933,
            sources=[
                dict(
                    name="primary",
                    url=f"mysql+aiomysql://root@127.0.0.1:{resources['mysql_port']}/{name}?charset=utf8mb4",
                    role="primary",
                    weight=100,
                    pool=None,
                    tls=None,
                )
            ],
        )
        models["security"].update(enabled=True, permission_cache_enabled=False)
        models["data_permission"].update(enabled=True, cache_enabled=False)
        models["cache"].update(enabled=True, host="127.0.0.1", port=resources["redis_port"])
        models["ip"].update(enabled=True, local_enabled=False)
        models["protection"]["enabled"] = True
        models["qr_login"]["enabled"] = False
        models["system"].update(
            workload_credential=uuid4().hex + uuid4().hex,
            message_signing_key=uuid4().hex + uuid4().hex,
            sms_callback_token=uuid4().hex + uuid4().hex,
            refresh_cookie_secure=False,
            allowed_origins=["http://testserver"],
        )
        models["member_auth"].update(refresh_cookie_secure=False)
        (folder / "application.yaml").write_text(
            yaml.safe_dump(values, allow_unicode=True), encoding="utf-8"
        )
        namespace = "readonly-seed:" + uuid4().hex + ":"
        with pytest.MonkeyPatch.context() as patch:
            patch.setattr(
                CacheKeyResolver,
                "build_prefix",
                staticmethod(partial(cls._cache_prefix, namespace, CacheKeyResolver.build_prefix)),
            )
            with Redis(
                host="127.0.0.1", port=resources["redis_port"], db=0, decode_responses=True
            ) as redis:
                verify_live_redis(redis, resources, db=0)
                try:
                    app = StarterServer.create_app(base_dir=folder, app_env="dev", environ={})
                    bind_application_database(app, owned_mysql_checkout(resources, name))
                    async with app.router.lifespan_context(app):
                        yield app
                finally:
                    verify_live_redis(redis, resources, db=0)
                    for prefix in (
                        namespace,
                        "cache_generation:prefix:" + namespace,
                        "lock:cache_lock:default:" + namespace,
                        "lock:" + namespace,
                    ):
                        for key in redis.scan_iter(match=prefix + "*"):
                            redis.delete(key)

    @staticmethod
    def _cache_prefix(namespace, original, cache_key):
        """给真实缓存键添加测试专用前缀。"""
        return namespace + original(cache_key)

    @pytest_asyncio.fixture(scope="class", loop_scope="class")
    @classmethod
    async def demo_client(cls, readonly_app, readonly_database):
        """使用本轮测试初始化的演示口令完成真实登录，再携带服务端签发的令牌。"""
        __tracebackhide__ = True
        _, name, _, _ = readonly_database
        async with AsyncClient(
            transport=ASGITransport(app=readonly_app), base_url="http://testserver"
        ) as client:
            result = (
                await client.post(
                    "/admin-api/system/auth/login",
                    json={
                        "username": "demo",
                        "password": cls._CREDENTIALS_BY_DB[name]["demo_password"],
                    },
                )
            ).json()
            _check_readonly(result["code"] == 0, "demo-login")
            client.headers["Authorization"] = "Bearer " + result["data"]["accessToken"]
            yield client

    @pytest_asyncio.fixture(scope="class", loop_scope="class")
    @classmethod
    async def readonly_admin_client(cls, readonly_app, readonly_database):
        """使用本轮测试初始化的管理员令牌验证正常写入及角色授权。"""
        __tracebackhide__ = True
        _, name, _, _ = readonly_database
        async with AsyncClient(
            transport=ASGITransport(app=readonly_app), base_url="http://testserver"
        ) as client:
            result = (
                await client.post(
                    "/admin-api/system/auth/login",
                    json={
                        "username": "admin",
                        "password": cls._CREDENTIALS_BY_DB[name]["admin_password"],
                    },
                )
            ).json()
            _check_readonly(result["code"] == 0, "admin-login")
            client.headers["Authorization"] = "Bearer " + result["data"]["accessToken"]
            yield client

    @staticmethod
    def _demo_profile_state(connection):
        """读取拒写前后的账号和个人资料，确认保护发生在持久化之前。"""
        with connection.cursor() as cursor:
            cursor.execute(
                "SELECT password, nickname, mobile, avatar, credential_revision "
                "FROM system_users WHERE username = 'demo' AND deleted = 0"
            )
            account = cursor.fetchone()
            cursor.execute(
                "SELECT p.* FROM system_user_profiles p JOIN system_users u ON u.id = p.user_id "
                "WHERE u.username = 'demo' AND u.deleted = 0"
            )
            return account, cursor.fetchall()

    async def test_demo_identity_and_readonly_role_are_seeded(self, readonly_database):
        """演示账号、昵称和唯一只读角色由初始化 SQL 提供。"""
        _, _, connection, _ = readonly_database
        with connection.cursor() as cursor:
            cursor.execute(
                "SELECT u.username, u.nickname, r.code, r.name "
                "FROM system_users u JOIN system_user_role ur ON ur.user_id = u.id "
                "JOIN system_role r ON r.id = ur.role_id "
                "WHERE u.username = 'demo' AND u.deleted = 0 "
                "AND ur.deleted = 0 AND r.deleted = 0"
            )
            assert cursor.fetchall() == (("demo", "演示用户", "readonly", "只读演示"),)

    async def test_common_and_readonly_grant_accessible_pages_and_safe_reads(
        self, readonly_database
    ):
        """普通与只读角色只授予可查询的页面及其安全按钮，保留菜单的父级必须获授权。"""
        _, _, connection, _ = readonly_database
        with connection.cursor() as cursor:
            cursor.execute(
                "SELECT id, parent_id, kind, permission, component FROM system_menu WHERE deleted = 0"
            )
            rows = cursor.fetchall()
            blocked_pages = {
                parent_id
                for _, parent_id, _, permission, _ in rows
                if permission in self.BLOCKED_PERMISSIONS
            }
            assert len(blocked_pages) == 5
            crm_ids = {10000000300001, *range(10000000300101, 10000000300113)}
            im_ids = {
                10000000400001,
                10000000400101,
                10000000400102,
                10000000400201,
                10000000400202,
                10000000400301,
                10000000400302,
                10000000400303,
            }
            pay_ids = {row[0] for row in rows if 10000000500001 <= row[0] <= 10000000500699}
            assert len(pay_ids) == 27
            product_ids = {row[0] for row in rows if 10000000600001 <= row[0] <= 10000000600406}
            assert len(product_ids) == 22
            bpm_ids = {row[0] for row in rows if 10000000700001 <= row[0] <= 10000000700504}
            assert len(bpm_ids) == 15
            assert crm_ids | im_ids <= {row[0] for row in rows}
            policy = SystemAccessPolicyServiceImpl()
            menus = [
                (menu_id, parent_id, kind, permission)
                for menu_id, parent_id, kind, permission, component in rows
                if policy.is_delegatable_menu(MenuDO(permission=permission, component=component))
            ]
            expected = {
                menu_id
                for menu_id, parent_id, kind, permission in menus
                if menu_id not in crm_ids
                and menu_id not in im_ids
                and menu_id not in pay_ids
                and menu_id not in product_ids
                and menu_id not in bpm_ids
                and menu_id not in blocked_pages
                and parent_id not in blocked_pages
                and (
                    kind == "page"
                    or (
                        permission.rsplit(":", 1)[-1] in self.READ_ACTIONS
                        and permission not in self.BLOCKED_PERMISSIONS
                    )
                )
            }
            # 只保留可读页面和操作所需的上级目录。
            parents = {menu_id: parent_id for menu_id, parent_id, _, _ in menus}
            for menu_id in tuple(expected):
                parent_id = parents[menu_id]
                while parent_id != 0 and parent_id not in expected:
                    expected.add(parent_id)
                    parent_id = parents[parent_id]
            assert len(expected) == 84
            assert (
                sum(
                    menu_id in expected and kind in {"group", "page"}
                    for menu_id, _, kind, _ in menus
                )
                == 49
            )
            for role in ("common", "readonly"):
                cursor.execute(
                    "SELECT rm.menu_id FROM system_role_menu rm "
                    "JOIN system_role r ON r.id = rm.role_id "
                    "WHERE r.code = %s "
                    "AND rm.deleted = 0 AND r.deleted = 0",
                    (role,),
                )
                grants = [row[0] for row in cursor.fetchall()]
                assert crm_ids.isdisjoint(grants), role
                assert im_ids.isdisjoint(grants), role
                assert pay_ids.isdisjoint(grants), role
                assert product_ids.isdisjoint(grants), role
                assert bpm_ids.isdisjoint(grants), role
                assert set(grants) == expected, role
                assert len(grants) == len(expected), role
                assert all(
                    parent_id == 0 or parent_id in grants
                    for menu_id, parent_id, _, _ in menus
                    if menu_id in grants
                ), role
                assert all(
                    any(
                        child_parent_id == menu_id and child_id in grants
                        for child_id, child_parent_id, _, _ in menus
                    )
                    for menu_id, _, kind, _ in menus
                    if menu_id in grants and kind == "group"
                ), role

    async def test_demo_login_exposes_only_read_permissions(self, demo_client, readonly_database):
        """真实权限接口只返回只读角色和已授权查询码，且用户查询可调用。"""
        response = (await demo_client.get("/admin-api/system/auth/get-permission-info")).json()
        _check_readonly(response["code"] == 0, "permissions")
        info = response["data"]
        assert info["user"]["username"] == "demo"
        assert info["user"]["nickname"] == "演示用户"
        assert info["roles"] == ["readonly"]
        permissions = set(info["permissions"])
        assert permissions
        assert all(code.rsplit(":", 1)[-1] in self.READ_ACTIONS for code in permissions)
        assert not permissions.intersection(self.BLOCKED_PERMISSIONS)
        _, _, connection, _ = readonly_database
        with connection.cursor() as cursor:
            cursor.execute(
                "SELECT m.permission FROM system_menu m "
                "JOIN system_role_menu rm ON rm.menu_id = m.id "
                "JOIN system_role r ON r.id = rm.role_id "
                "WHERE r.code = 'readonly' AND m.permission <> '' "
                "AND m.deleted = 0 AND rm.deleted = 0 AND r.deleted = 0"
            )
            assert permissions == {row[0] for row in cursor.fetchall()}
        query = (await demo_client.get("/admin-api/system/user/page")).json()
        _check_readonly(query["code"] == 0, "user-page")

    async def test_demo_cannot_create_role(self, demo_client, readonly_database):
        """只读角色在业务权限判断前拒绝写请求，数据库没有产生角色。"""
        code = "readonly_must_not_create"
        response = await demo_client.post(
            "/admin-api/system/permission/role/create",
            json={"name": "禁止创建", "code": code, "sort": 1},
        )
        _check_readonly(response.json()["code"] == 901, "role-denied")
        _, _, connection, _ = readonly_database
        with connection.cursor() as cursor:
            cursor.execute("SELECT COUNT(*) FROM system_role WHERE code = %s", (code,))
            assert cursor.fetchone() == (0,)

    async def test_demo_cannot_trigger_data_source_connection(self, demo_client):
        """数据源查询码同时控制连接测试，因此演示角色不得获得该权限。"""
        response = await demo_client.post(
            "/admin-api/infra/data-source/test", params={"id": "10200000010001"}
        )
        _check_readonly(response.json()["code"] == 901, "data-source-denied")

    async def test_oauth2_client_queries_do_not_return_seeded_secret(
        self, demo_client, readonly_admin_client, readonly_database
    ):
        """OAuth2 客户端查询收归超管，演示账号被拒；超管查询详情与列表也不泄露真实密钥。"""
        __tracebackhide__ = True
        _, _, connection, _ = readonly_database
        client_id, secret = _read_client(
            connection, "SELECT id, secret FROM system_oauth2_client WHERE client_id = 'default'"
        )
        for denied in (
            await demo_client.get(
                "/admin-api/system/oauth2/client/get", params={"id": str(client_id)}
            ),
            await demo_client.get("/admin-api/system/oauth2/client/page"),
        ):
            _check_readonly(
                denied.json()["code"] == SecurityErrorCodes.DENIED.code, "client-denied"
            )
            _check_readonly(secret not in denied.text, "denied-secret")
        detail = await readonly_admin_client.get(
            "/admin-api/system/oauth2/client/get", params={"id": str(client_id)}
        )
        page = await readonly_admin_client.get("/admin-api/system/oauth2/client/page")
        for response in (detail, page):
            _check_readonly(response.json()["code"] == 0, "client-query")
            _check_readonly(secret not in response.text, "response-secret")
        _check_readonly("secret" not in detail.json()["data"], "detail-field")
        _check_readonly(
            all("secret" not in row for row in page.json()["data"]["items"]), "page-field"
        )

    @pytest.mark.parametrize(
        ("locale", "message"),
        [
            ("zh-CN", "演示账号只能查看，不能修改"),
            ("en-US", "Demo accounts can only view data, not modify it"),
        ],
    )
    async def test_demo_cannot_update_personal_profile(
        self, demo_client, readonly_database, locale, message
    ):
        """只需登录的个人资料入口也必须拒绝只读账号写入。"""
        _, _, connection, _ = readonly_database
        before = self._demo_profile_state(connection)
        response = await demo_client.put(
            "/admin-api/system/user/profile/update",
            json={"nickname": "不应保存", "bio": "不应新增个人资料"},
            headers={"Accept-Language": locale},
        )
        _check_readonly(response.json()["code"] == 901, "profile-denied")
        _check_readonly(response.json()["message"] == message, "profile-message")
        _check_readonly(self._demo_profile_state(connection) == before, "profile-unchanged")

    async def test_demo_cannot_update_password(self, demo_client, readonly_database):
        """提供正确旧密码也不能修改演示密码，密码和凭据版本均不改变。"""
        _, name, connection, _ = readonly_database
        before = self._demo_profile_state(connection)
        response = await demo_client.put(
            "/admin-api/system/user/profile/update-password",
            json={
                "oldPassword": self._CREDENTIALS_BY_DB[name]["demo_password"],
                "newPassword": "changed123456",
            },
        )
        _check_readonly(response.json()["code"] == 901, "password-denied")
        _check_readonly(self._demo_profile_state(connection) == before, "password-unchanged")

    async def test_demo_cannot_upload_avatar(self, demo_client, readonly_database):
        """业务头像上传在解析 multipart 和存储文件前拒绝。"""
        _, _, connection, _ = readonly_database
        with connection.cursor() as cursor:
            cursor.execute("SELECT COUNT(*) FROM infra_file")
            before = cursor.fetchone()
        response = await demo_client.post(
            "/admin-api/infra/file/business-upload",
            data={"usage": "avatar"},
            files={"file": ("demo.png", b"readonly-avatar", "image/png")},
        )
        _check_readonly(response.json()["code"] == 901, "avatar-denied")
        with connection.cursor() as cursor:
            cursor.execute("SELECT COUNT(*) FROM infra_file")
            assert cursor.fetchone() == before

    async def test_demo_cannot_bind_mobile(self, demo_client, readonly_database):
        """登录即用的绑定接口不得改变演示手机号。"""
        _, _, connection, _ = readonly_database
        before = self._demo_profile_state(connection)
        response = await demo_client.post(
            "/admin-api/system/auth/bind-mobile",
            json={"mobile": "13800138999", "code": "123456"},
        )
        _check_readonly(response.json()["code"] == 901, "mobile-denied")
        _check_readonly(self._demo_profile_state(connection) == before, "mobile-unchanged")

    @pytest.mark.parametrize(
        "path",
        ["register", "reset-password", "send-password-reset-code", "send-bind-mobile-code"],
    )
    async def test_auth_prefix_does_not_bypass_readonly_guard(self, demo_client, path):
        """认证前缀下未列入白名单的请求仍在正文校验之前被拒绝。"""
        response = await demo_client.post(
            f"/admin-api/system/auth/{path}",
            json={},
        )
        _check_readonly(response.json()["code"] == 901, "auth-denied")

    async def test_basic_client_can_check_demo_token(self, demo_client, readonly_database):
        """公开 OAuth2 接口继续由 Basic 客户端认证，不误判为演示账号写操作。"""
        _, _, connection, _ = readonly_database
        __tracebackhide__ = True
        client_id, secret = _read_client(
            connection,
            "SELECT client_id, secret FROM system_oauth2_client WHERE client_id = 'default'",
        )
        token = demo_client.headers["Authorization"].removeprefix("Bearer ")
        # HTTPX 的请求日志会包含查询串中的令牌。
        with patch.object(logging.getLogger("httpx"), "disabled", True):
            response = await demo_client.post(
                "/admin-api/system/oauth2/open/check-token",
                params={"token": token},
                auth=BasicAuth(client_id, secret),
            )
        _check_readonly(response.json()["code"] == 0, "check-token")
        _check_readonly(response.json()["data"]["clientId"] == client_id, "client-id")
        _check_readonly(response.json()["data"]["accessToken"] == token, "token-value")

    async def test_demo_can_refresh_and_logout(self, readonly_app, readonly_database):
        """演示会话允许再次登录、有效或过期 Bearer 刷新及登出。"""
        __tracebackhide__ = True
        _, name, connection, _ = readonly_database
        async with AsyncClient(
            transport=ASGITransport(app=readonly_app),
            base_url="http://testserver",
            headers={"Origin": "http://testserver"},
        ) as client:
            demo_password = self._CREDENTIALS_BY_DB[name]["demo_password"]
            login = (
                await client.post(
                    "/admin-api/system/auth/login",
                    json={"username": "demo", "password": demo_password},
                )
            ).json()
            _check_readonly(login["code"] == 0, "first-login")
            client.headers["Authorization"] = "Bearer " + login["data"]["accessToken"]
            second_login = (
                await client.post(
                    "/admin-api/system/auth/login",
                    json={"username": "demo", "password": demo_password},
                )
            ).json()
            _check_readonly(second_login["code"] == 0, "second-login")
            client.headers["Authorization"] = "Bearer " + second_login["data"]["accessToken"]
            refreshed = (await client.post("/admin-api/system/auth/refresh-token")).json()
            _check_readonly(refreshed["code"] == 0, "refresh")
            _check_readonly(
                refreshed["data"]["accessToken"] != second_login["data"]["accessToken"],
                "refresh-token",
            )
            client.headers["Authorization"] = "Bearer " + refreshed["data"]["accessToken"]
            _check_readonly(
                (await client.get("/admin-api/system/user/profile/get")).json()["code"] == 0,
                "profile",
            )
            with connection.cursor() as cursor:
                cursor.execute(
                    "UPDATE system_oauth2_access_token SET expires_time = '2000-01-01 00:00:00' "
                    "WHERE token_digest = %s",
                    (OpaqueToken.digest(refreshed["data"]["accessToken"]),),
                )
                assert cursor.rowcount == 1
            expired = (await client.get("/admin-api/system/user/profile/get")).json()
            _check_readonly(expired["code"] == SecurityErrorCodes.EXPIRED.code, "expired")
            renewed = (await client.post("/admin-api/system/auth/refresh-token")).json()
            _check_readonly(renewed["code"] == 0, "renew")
            _check_readonly(
                renewed["data"]["accessToken"] != refreshed["data"]["accessToken"], "renew-token"
            )
            client.headers["Authorization"] = "Bearer " + renewed["data"]["accessToken"]
            logout = (await client.post("/admin-api/system/auth/logout")).json()
            _check_readonly(logout["code"] == 0, "logout")
            _check_readonly(
                (await client.get("/admin-api/system/user/profile/get")).json()["code"] != 0,
                "after-logout",
            )

    async def test_admin_can_update_profile_and_create_role(
        self, readonly_admin_client, readonly_database
    ):
        """管理员可以持久化个人资料和创建角色。"""
        _, _, connection, _ = readonly_database
        with connection.cursor() as cursor:
            cursor.execute("SELECT nickname FROM system_users WHERE username = 'admin'")
            original_nickname = cursor.fetchone()[0]
        response = await readonly_admin_client.put(
            "/admin-api/system/user/profile/update", json={"nickname": "管理员写入验证"}
        )
        _check_readonly(response.json()["code"] == 0, "profile-update")
        try:
            with connection.cursor() as cursor:
                cursor.execute("SELECT nickname FROM system_users WHERE username = 'admin'")
                assert cursor.fetchone() == ("管理员写入验证",)
            created = (
                await readonly_admin_client.post(
                    "/admin-api/system/permission/role/create",
                    json={"name": "可写验证角色", "code": "readonly_check_admin_write", "sort": 1},
                )
            ).json()
            _check_readonly(created["code"] == 0, "create-role")
            with connection.cursor() as cursor:
                cursor.execute("SELECT code FROM system_role WHERE id = %s", (created["data"],))
                assert cursor.fetchone() == ("readonly_check_admin_write",)
        finally:
            restored = await readonly_admin_client.put(
                "/admin-api/system/user/profile/update", json={"nickname": original_nickname}
            )
            _check_readonly(restored.json()["code"] == 0, "restore-profile")

    async def test_readonly_role_restricts_other_accounts_after_grant(
        self, readonly_app, readonly_admin_client, readonly_database
    ):
        """给非 demo 账号增加只读角色后立即阻止写入，撤销后恢复原权限。"""
        _, name, connection, _ = readonly_database
        with connection.cursor() as cursor:
            cursor.execute("SELECT id, nickname FROM system_users WHERE username = 'dushan'")
            user_id, nickname = cursor.fetchone()
            cursor.execute("SELECT id FROM system_role WHERE code = 'readonly'")
            readonly_id = cursor.fetchone()[0]
            cursor.execute(
                "SELECT role_id FROM system_user_role WHERE user_id = %s AND deleted = 0",
                (user_id,),
            )
            original_role_ids = [str(row[0]) for row in cursor.fetchall()]
        async with AsyncClient(
            transport=ASGITransport(app=readonly_app), base_url="http://testserver"
        ) as client:
            login = (
                await client.post(
                    "/admin-api/system/auth/login",
                    json={
                        "username": "dushan",
                        "password": self._CREDENTIALS_BY_DB[name]["dushan_password"],
                    },
                )
            ).json()
            _check_readonly(login["code"] == 0, "login")
            client.headers["Authorization"] = "Bearer " + login["data"]["accessToken"]
            before_grant = await client.put(
                "/admin-api/system/user/profile/update", json={"nickname": nickname}
            )
            _check_readonly(before_grant.json()["code"] == 0, "before-grant")
            before_role_grant = (
                await readonly_admin_client.get(
                    "/admin-api/system/permission/list-user-roles",
                    params={"userId": str(user_id)},
                )
            ).json()
            _check_readonly(before_role_grant["code"] == 0, "before-role")
            granted = await readonly_admin_client.post(
                "/admin-api/system/permission/assign-user-role",
                json={
                    "userId": str(user_id),
                    "roleIds": [*original_role_ids, str(readonly_id)],
                    "authorizationRevision": before_role_grant["data"]["authorizationRevision"],
                },
            )
            _check_readonly(granted.json()["code"] == 0, "grant")
            try:
                response = await client.put(
                    "/admin-api/system/user/profile/update", json={"nickname": "不应写入其他账号"}
                )
                _check_readonly(response.json()["code"] == 901, "write-denied")
                with connection.cursor() as cursor:
                    cursor.execute("SELECT nickname FROM system_users WHERE id = %s", (user_id,))
                    assert cursor.fetchone() == (nickname,)
            finally:
                before_restore = (
                    await readonly_admin_client.get(
                        "/admin-api/system/permission/list-user-roles",
                        params={"userId": str(user_id)},
                    )
                ).json()
                _check_readonly(before_restore["code"] == 0, "before-restore")
                restored = await readonly_admin_client.post(
                    "/admin-api/system/permission/assign-user-role",
                    json={
                        "userId": str(user_id),
                        "roleIds": original_role_ids,
                        "authorizationRevision": before_restore["data"]["authorizationRevision"],
                    },
                )
                _check_readonly(restored.json()["code"] == 0, "restore")
            after_revoke = await client.put(
                "/admin-api/system/user/profile/update", json={"nickname": nickname}
            )
            _check_readonly(after_revoke.json()["code"] == 0, "revoke")

    async def test_seed_replay_does_not_duplicate_demo_or_grants(self, readonly_database):
        """重放全部种子后账号、关系、IM 运营配置、客服节点和调度任务保持不变。"""
        _, _, connection, sql_files = readonly_database
        queries = (
            "SELECT id, username FROM system_users WHERE username = 'demo'",
            "SELECT id, code FROM system_role WHERE code IN ('common', 'readonly') ORDER BY id",
            "SELECT id, user_id, role_id FROM system_user_role ORDER BY id",
            "SELECT id, role_id, menu_id FROM system_role_menu ORDER BY id",
            "SELECT id, assignment_mode, max_concurrent_per_agent, version, dispatch_no "
            "FROM im_config",
            "SELECT id, permission FROM system_menu "
            "WHERE id BETWEEN 10000000400201 AND 10000000400303 ORDER BY id",
            "SELECT id, handler_name, cron_expression, status, max_instances FROM infra_job "
            "WHERE handler_name='im.service.dispatch' AND deleted=0",
            "SELECT app_code, status, version FROM pay_app",
            "SELECT handler_name, status FROM infra_job WHERE handler_name LIKE 'pay.%' ORDER BY id",
            "SELECT menu_id FROM system_role_menu WHERE menu_id BETWEEN 10000000500001 AND 10000000500699",
            "SELECT id FROM pay_channel",
            "SELECT kind, status, COUNT(*) FROM system_menu "
            "WHERE id BETWEEN 10000000500001 AND 10000000500699 GROUP BY kind, status ORDER BY kind",
            "SELECT permission, status FROM system_menu "
            "WHERE id BETWEEN 10000000500001 AND 10000000500699 "
            "AND permission LIKE '%:mock-pay' ORDER BY permission",
        )
        with connection.cursor() as cursor:
            cursor.execute(
                "UPDATE im_config SET assignment_mode='auto', max_concurrent_per_agent=7, "
                "version=2, dispatch_no=37 WHERE id=10500000020001"
            )
            cursor.execute(
                "SELECT permission FROM system_menu WHERE status=0 "
                "AND id BETWEEN 10000000500001 AND 10000000500699 ORDER BY permission"
            )
            assert cursor.fetchall() == (("pay:demo-order:mock-pay",), ("pay:order:mock-pay",))
            # 仅启用模拟按钮，重放基础种子不能重置运营选择或追加角色授权。
            script = Path(__file__).parents[1] / "module_pay/contracts/dev-activation.sql"
            cursor.execute(script.read_text(encoding="utf-8"))
            assert cursor.rowcount == 1
            assert cursor.nextset() and cursor.rowcount == 1
            before = []
            for query in queries:
                cursor.execute(query)
                before.append(cursor.fetchall())
            assert before[0]
            assert before[4] == ((10500000020001, "auto", 7, 2, 37),)
            assert before[6] == ((10500000050001, "im.service.dispatch", "* * * * *", 1, 1),)
            assert before[7] == (("DEMO", 0, 1),)
            assert before[8] == (
                ("pay.order.sync", 1),
                ("pay.refund.sync", 1),
                ("pay.notice.dispatch", 1),
            )
            assert before[9] == before[10] == ()
            assert before[11] == (("action", 1, 20), ("group", 1, 1), ("page", 1, 6))
            assert before[12] == (("pay:demo-order:mock-pay", 1), ("pay:order:mock-pay", 1))
            assert before[5] == (
                (10000000400201, ""),
                (10000000400202, "im:service:serve"),
                (10000000400301, ""),
                (10000000400302, "im:config:query"),
                (10000000400303, "im:config:save"),
            )
            for path in sql_files:
                if not path.name.startswith("00_"):
                    cursor.execute(path.read_text(encoding="utf-8"))
                    while cursor.nextset():
                        pass
            for query, expected in zip(queries, before, strict=True):
                cursor.execute(query)
                assert cursor.fetchall() == expected


def _write_readonly_test_manifest(
    repo_root: Path,
    *,
    resource_root: Path | None = None,
    redis_pid: int = 33552,
    redis_server_pid: int = 2257,
) -> tuple[Path, dict]:
    import json

    temp_root = repo_root / "Temp"
    root = (temp_root / "readonly-resources") if resource_root is None else resource_root
    mysql_dir = root / "mysql" / "data"
    mysql_bin = root / "mysql" / "bin"
    redis_dir = root / "redis"
    lock_dir = root / "locks"
    for directory in (mysql_dir, mysql_bin, redis_dir, lock_dir):
        directory.mkdir(parents=True, exist_ok=True)
    redis_resolved = redis_dir.resolve()
    redis_raw = (
        f"/cygdrive/{redis_resolved.drive[0].lower()}{redis_resolved.as_posix()[2:]}"
        if redis_resolved.drive
        else redis_resolved.as_posix()
    )
    manifest = {
        "schema_version": 2,
        "run_id": "readonly-run-0001",
        "resource_root": str(root),
        "lock_dir": str(lock_dir),
        "mysql_bin": str(mysql_bin),
        "mysql_datadir": str(mysql_dir),
        "mysql_port": 33181,
        "mysql_pid": 41001,
        "mysql_pid_file": str(mysql_dir / "mysqld.pid"),
        "mysql_server_uuid": "uuid-readonly-0001",
        "redis_dir": redis_raw,
        "redis_dir_resolved": str(redis_resolved),
        "redis_port": 6381,
        "redis_pid": redis_pid,
        "redis_server_pid": redis_server_pid,
        "redis_run_id": "redis-run-readonly-0001",
        "allowed_redis_dbs": [0, 13],
    }
    manifest_path = root / "resources.json"
    manifest_path.write_text(json.dumps(manifest), encoding="utf-8")
    return manifest_path, manifest


def test_readonly_database_rejects_invalid_prefix_foreign_root_port_reuse_and_create_failure(
    tmp_path, monkeypatch
):
    """经由真实 readonly_database 入口验证：缺清单跳过、非法前缀零连接、异根零连接、端口复用零建删、建库失败零删库。"""
    from types import SimpleNamespace

    import fixtures.resource_ownership as ownership

    monkeypatch.setattr(ownership, "REPO_ROOT", tmp_path)
    manifest_path, manifest = _write_readonly_test_manifest(tmp_path)
    fixture_fn = TestReadonlySeed.readonly_database.__wrapped__.__func__

    connect_calls = []
    executed_sql = []
    mode = {"value": "port_reuse"}

    class FakeCursor:
        def __init__(self):
            self._row = None

        def __enter__(self):
            return self

        def __exit__(self, *_args):
            return False

        def execute(self, sql, _params=None):
            executed_sql.append(sql)
            if "SELECT @@datadir" in sql:
                uuid_val = (
                    "uuid-foreign-instance"
                    if mode["value"] == "port_reuse"
                    else manifest["mysql_server_uuid"]
                )
                self._row = (
                    manifest["mysql_datadir"],
                    manifest["mysql_port"],
                    uuid_val,
                    manifest["mysql_pid_file"],
                    manifest["run_id"],
                )
            elif sql.startswith("CREATE DATABASE") and mode["value"] == "create_fails":
                raise RuntimeError("disk full during CREATE DATABASE")

        def fetchone(self):
            row, self._row = self._row, None
            return row

        def nextset(self):
            return False

    class FakeConnection:
        def cursor(self):
            return FakeCursor()

        def close(self):
            pass

    def fake_connect(**kwargs):
        connect_calls.append(kwargs)
        return FakeConnection()

    monkeypatch.setattr(pymysql, "connect", fake_connect)

    monkeypatch.delenv("DUSHAN_SYSTEM_RESOURCES", raising=False)
    with pytest.raises(pytest.skip.Exception):
        next(fixture_fn(TestReadonlySeed, SimpleNamespace(param="module_order")))
    assert connect_calls == []

    monkeypatch.setenv("DUSHAN_SYSTEM_RESOURCES", str(manifest_path))
    for bad_prefix in ("bad;drop_", "x" * 32):
        monkeypatch.setenv("DUSHAN_TEST_DATABASE_PREFIX", bad_prefix)
        with pytest.raises(ValueError):
            next(fixture_fn(TestReadonlySeed, SimpleNamespace(param="module_order")))
    assert connect_calls == []

    monkeypatch.delenv("DUSHAN_TEST_DATABASE_PREFIX", raising=False)
    foreign_path, _ = _write_readonly_test_manifest(
        tmp_path, resource_root=tmp_path / "outside-temp"
    )
    monkeypatch.setenv("DUSHAN_SYSTEM_RESOURCES", str(foreign_path))
    with pytest.raises(ownership.ResourceOwnershipError):
        next(fixture_fn(TestReadonlySeed, SimpleNamespace(param="module_order")))
    assert connect_calls == []

    monkeypatch.setenv("DUSHAN_SYSTEM_RESOURCES", str(manifest_path))
    mode["value"] = "port_reuse"
    with pytest.raises(ownership.ResourceOwnershipError, match="实时 MySQL 实例标识与清单不符"):
        next(fixture_fn(TestReadonlySeed, SimpleNamespace(param="module_order")))
    assert len(connect_calls) == 1
    assert not any("CREATE DATABASE" in sql or "DROP DATABASE" in sql for sql in executed_sql)

    executed_sql.clear()
    mode["value"] = "create_fails"
    with pytest.raises(RuntimeError, match="disk full"):
        next(fixture_fn(TestReadonlySeed, SimpleNamespace(param="module_order")))
    assert any(sql.startswith("CREATE DATABASE") for sql in executed_sql)
    assert not any("DROP DATABASE" in sql for sql in executed_sql)


@pytest.mark.asyncio
async def test_readonly_app_rechecks_live_redis_before_and_after_cleanup(
    tmp_path, tmp_path_factory, monkeypatch
):
    """经由真实 readonly_app 入口验证：入场与退出删键前复验 Redis 身份（含 Cygwin 路径与独立服务端 PID），失配零删键，正常零 FLUSHDB。"""
    import sys
    from contextlib import asynccontextmanager
    from types import SimpleNamespace

    import fixtures.resource_ownership as ownership

    monkeypatch.setattr(ownership, "REPO_ROOT", tmp_path)
    manifest_path, _ = _write_readonly_test_manifest(tmp_path)
    resources = ownership.load_system_resources(str(manifest_path), repo_root=tmp_path)

    state = {
        "run_id": resources["redis_run_id"],
        "server_pid": resources["redis_server_pid"],
        "dir": resources["redis_dir"],
        "created_apps": 0,
        "deleted_keys": [],
        "flushdb_calls": 0,
        "scan_calls": 0,
    }

    class FakeRedis:
        def __init__(self, **_kwargs):
            pass

        def __enter__(self):
            return self

        def __exit__(self, *_args):
            return False

        def config_get(self, key):
            assert key == "dir"
            return {"dir": state["dir"]}

        def info(self, section):
            assert section == "server"
            return {
                "run_id": state["run_id"],
                "process_id": state["server_pid"],
                "tcp_port": resources["redis_port"],
            }

        def scan_iter(self, match):
            state["scan_calls"] += 1
            if match.startswith("readonly-seed:"):
                return [f"{match[:-1]}demo-key"]
            return []

        def delete(self, key):
            state["deleted_keys"].append(key)

        def flushdb(self):
            state["flushdb_calls"] += 1

    @asynccontextmanager
    async def fake_lifespan(_app):
        yield

    def fake_create_app(**_kwargs):
        state["created_apps"] += 1
        return SimpleNamespace(router=SimpleNamespace(lifespan_context=fake_lifespan))

    monkeypatch.setattr(sys.modules[__name__], "Redis", FakeRedis)
    monkeypatch.setattr(StarterServer, "create_app", staticmethod(fake_create_app))

    app_fixture = TestReadonlySeed.readonly_app.__wrapped__.__func__

    state["run_id"] = "redis-run-foreign"
    gen = app_fixture(
        TestReadonlySeed, (resources, "readonly_seed_case", None, []), tmp_path_factory
    )
    with pytest.raises(ownership.ResourceOwnershipError):
        await anext(gen)
    assert state["created_apps"] == 0
    assert state["scan_calls"] == 0
    assert state["deleted_keys"] == []
    assert state["flushdb_calls"] == 0

    state["run_id"] = resources["redis_run_id"]
    gen = app_fixture(
        TestReadonlySeed, (resources, "readonly_seed_case", None, []), tmp_path_factory
    )
    await anext(gen)
    assert state["created_apps"] == 1
    state["run_id"] = "redis-run-swapped-midflight"
    with pytest.raises(ownership.ResourceOwnershipError):
        await anext(gen)
    assert state["scan_calls"] == 0
    assert state["deleted_keys"] == []
    assert state["flushdb_calls"] == 0

    state["run_id"] = resources["redis_run_id"]
    gen = app_fixture(
        TestReadonlySeed, (resources, "readonly_seed_case", None, []), tmp_path_factory
    )
    await anext(gen)
    with pytest.raises(StopAsyncIteration):
        await anext(gen)
    assert len(state["deleted_keys"]) == 1
    assert state["deleted_keys"][0].startswith("readonly-seed:")
    assert state["flushdb_calls"] == 0


@pytest.mark.asyncio
@pytest.mark.parametrize("case", ["denied", "detail", "echo", "field", "page", "driver"])
async def test_client_query_failure_keeps_response_and_secret_private(case, caplog, capsys):
    import asyncio
    from unittest.mock import AsyncMock, MagicMock

    from httpx import Response

    marker = uuid4().hex
    connection = MagicMock()
    cursor = connection.cursor.return_value.__enter__.return_value
    cursor.fetchone.return_value = (1, marker)
    if case == "driver":
        cursor.execute.side_effect = pymysql.err.OperationalError(2013, marker)
    denied = Response(
        200,
        json={
            "code": 0 if case == "denied" else SecurityErrorCodes.DENIED.code,
            "note": marker[::-1],
        },
    )
    demo = AsyncMock()
    demo.get.return_value = denied
    detail = {"secret": marker[::-1]} if case == "field" else {}
    page = [{"secret": marker[::-1]}] if case == "page" else []
    admin = AsyncMock()
    admin.get.side_effect = [
        Response(
            200,
            json={
                "code": 1 if case == "detail" else 0,
                "data": detail,
                "note": marker if case == "echo" else marker[::-1],
            },
        ),
        Response(200, json={"code": 0, "data": {"items": page}}),
    ]
    with pytest.raises(AssertionError) as caught:
        async with asyncio.timeout(5):
            await TestReadonlySeed().test_oauth2_client_queries_do_not_return_seeded_secret(
                demo, admin, (None, None, connection, ())
            )
    output = capsys.readouterr()
    report = str(caught.getrepr(style="short")) + caplog.text + output.out + output.err
    if marker in report or marker[::-1] in report or "SELECT id, secret" in report:
        pytest.fail("客户端查询失败诊断包含响应内容")
    if caught.value.__cause__ is not None or caught.value.__context__ is not None:
        pytest.fail("客户端查询诊断保留了原异常")
    step = {
        "denied": "client-denied",
        "detail": "client-query",
        "echo": "response-secret",
        "field": "detail-field",
        "page": "page-field",
        "driver": "client-read",
    }[case]
    code = "DRIVER_ERROR" if case == "driver" else "MISMATCH"
    assert str(caught.value) == f"mysql step={step} code={code}"
