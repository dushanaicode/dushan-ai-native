import asyncio
import base64
from contextlib import AsyncExitStack
from io import BytesIO
from uuid import uuid4

import pytest
from fastapi import FastAPI
from httpx import ASGITransport, AsyncClient
from openpyxl import load_workbook
from starlette.exceptions import HTTPException

from framework.common.enums import UserTypeEnum
from framework.common.exception.constants.global_error_code_constants import (
    GlobalErrorCodeConstants,
)
from framework.common.exception.exceptions.base_business_exception import BaseBusinessException
from framework.starter_data_permission.definitions.enums.data_scope import DataScope
from framework.starter_database.context.database_middleware import DatabaseMiddleware
from framework.starter_security.definitions.constants.security_error_codes import (
    SecurityErrorCodes,
)
from framework.starter_web.exception.global_exception_handler import GlobalExceptionHandler
from framework.starter_web.middleware.access_log_middleware import AccessLogMiddleware
from framework.starter_web.middleware.di_context_middleware import DiContextMiddleware
from framework.starter_web.middleware.request_context_middleware import RequestContextMiddleware
from framework.starter_web.middleware.web_exception_middleware import WebExceptionMiddleware
from framework.starter_web.routing.web_route import WebRoute
from module_infra.definitions.constants.error_code_constants import ErrorCodeConstants
from module_system.definitions.enums.logger.login_log_type_enum import LoginLogTypeEnum

pytestmark = pytest.mark.asyncio(loop_scope="module")

_LOGGER_MENU_IDS = [
    "10000000100001",
    "10000000100601",
    "10000000100611",
    "10000000100612",
    "10000000100613",
    "10000000100621",
    "10000000100622",
    "10000000100623",
    "10000000100624",
]


def _excel_data_rows(content: bytes) -> list[tuple]:
    workbook = load_workbook(BytesIO(content), read_only=True)
    try:
        rows = list(workbook.active.iter_rows(values_only=True))
        return rows[1:]
    finally:
        workbook.close()


async def _create_restricted_admin_client(
    admin_client, infra_app, *, username: str, dept_id: str, data_scope: DataScope
) -> tuple[str, str, AsyncClient]:
    suffix = uuid4().hex[:8]
    role_resp = (
        await admin_client.post(
            "/admin-api/system/permission/role/create",
            json={
                "name": f"LogRole{suffix}",
                "code": f"log_role_{suffix}",
                "sort": 50,
            },
        )
    ).json()
    assert role_resp["code"] == 0, role_resp
    role_id = role_resp["data"]

    menu_state = (
        await admin_client.get(
            "/admin-api/system/permission/list-role-menus", params={"roleId": role_id}
        )
    ).json()
    assert menu_state["code"] == 0, menu_state
    assign_menus = (
        await admin_client.post(
            "/admin-api/system/permission/assign-role-menu",
            json={
                "roleId": role_id,
                "menuIds": _LOGGER_MENU_IDS,
                "authorizationRevision": menu_state["data"]["authorizationRevision"],
            },
        )
    ).json()
    assert assign_menus["code"] == 0, assign_menus

    role_detail = (
        await admin_client.get("/admin-api/system/permission/role/get", params={"id": role_id})
    ).json()
    assert role_detail["code"] == 0, role_detail
    assign_scope = (
        await admin_client.post(
            "/admin-api/system/permission/assign-role-data-scope",
            json={
                "roleId": role_id,
                "dataScope": data_scope.code,
                "authorizationRevision": role_detail["data"]["authorizationRevision"],
            },
        )
    ).json()
    assert assign_scope["code"] == 0, assign_scope

    password = f"LogPass!{suffix}9"
    user_resp = (
        await admin_client.post(
            "/admin-api/system/user/create",
            json={
                "username": username,
                "nickname": f"日志测试{suffix}",
                "deptId": dept_id,
                "password": password,
            },
        )
    ).json()
    assert user_resp["code"] == 0, user_resp
    user_id = user_resp["data"]

    user_roles = (
        await admin_client.get(
            "/admin-api/system/permission/list-user-roles", params={"userId": user_id}
        )
    ).json()
    assert user_roles["code"] == 0, user_roles
    assign_user_role = (
        await admin_client.post(
            "/admin-api/system/permission/assign-user-role",
            json={
                "userId": user_id,
                "roleIds": [role_id],
                "authorizationRevision": user_roles["data"]["authorizationRevision"],
            },
        )
    ).json()
    assert assign_user_role["code"] == 0, assign_user_role

    client = AsyncClient(transport=ASGITransport(app=infra_app), base_url="http://testserver")
    login_resp = (
        await client.post(
            "/admin-api/system/auth/login",
            json={"username": username, "password": password},
        )
    ).json()
    assert login_resp["code"] == 0, login_resp
    client.headers["Authorization"] = "Bearer " + login_resp["data"]["accessToken"]
    return user_id, role_id, client


async def test_mysql_logger_subject_isolation_and_machine_client_audit(
    admin_client, infra_app, infra_database
):
    """真 MySQL/Redis：验证同号管理员与会员、本人与部门、全量分页/导出/处理隔离以及机器客户端访问审计入库。"""
    suffix = uuid4().hex[:8]
    async with AsyncExitStack() as stack:
        self_uid, _, self_client = await _create_restricted_admin_client(
            admin_client,
            infra_app,
            username=f"logself{suffix}",
            dept_id="10100000020002",
            data_scope=DataScope.SELF,
        )
        stack.push_async_callback(self_client.aclose)
        dept_uid, _, dept_client = await _create_restricted_admin_client(
            admin_client,
            infra_app,
            username=f"logdept{suffix}",
            dept_id="10100000020002",
            data_scope=DataScope.DEPT_ONLY,
        )
        stack.push_async_callback(dept_client.aclose)
        other_uid, _, other_client = await _create_restricted_admin_client(
            admin_client,
            infra_app,
            username=f"logother{suffix}",
            dept_id="10100000020003",
            data_scope=DataScope.SELF,
        )
        stack.push_async_callback(other_client.aclose)
        # 1. 创建真实机器客户端并请求人员专用访问日志接口：应被拒且保留 CLIENT(3) 访问审计记录
        oauth_client_id = f"audit-machine-{suffix}"
        oauth_secret = f"Machine-Audit-Secret-{suffix}-123456!Aa"
        created_client = (
            await admin_client.post(
                "/admin-api/system/oauth2/client/create",
                json={
                    "clientId": oauth_client_id,
                    "secret": oauth_secret,
                    "name": f"机器审计{suffix}",
                    "logo": "https://example.com/logo.png",
                    "status": 1,
                    "userType": UserTypeEnum.CLIENT.code,
                    "accessTokenValiditySeconds": 3600,
                    "refreshTokenValiditySeconds": 7200,
                    "redirectUris": ["https://example.com/callback"],
                    "authorizedGrantTypes": ["client_credentials"],
                    "scopes": [],
                },
            )
        ).json()
        assert created_client["code"] == 0, created_client
        machine_pk = int(created_client["data"])

        basic = base64.b64encode(f"{oauth_client_id}:{oauth_secret}".encode("utf-8")).decode(
            "ascii"
        )
        async with AsyncClient(
            transport=ASGITransport(app=infra_app), base_url="http://testserver"
        ) as machine_http:
            token_resp = (
                await machine_http.post(
                    "/admin-api/system/oauth2/open/token",
                    headers={"Authorization": f"Basic {basic}"},
                    data={"grant_type": "client_credentials"},
                )
            ).json()
            assert token_resp["code"] == 0, token_resp
            machine_token = token_resp["data"]["accessToken"]

            denied_resp = (
                await machine_http.get(
                    "/admin-api/infra/logger/api-access-log/page",
                    headers={"Authorization": f"Bearer {machine_token}"},
                )
            ).json()
            assert denied_resp["code"] == SecurityErrorCodes.DENIED.code, denied_resp

        with infra_database[2].cursor() as cursor:
            cursor.execute(
                "SELECT user_id, user_type, result_code FROM infra_api_access_log "
                "WHERE user_id = %s AND user_type = %s AND deleted = 0 ORDER BY id DESC LIMIT 1",
                (machine_pk, UserTypeEnum.CLIENT.code),
            )
            machine_log = cursor.fetchone()
            cursor.execute(
                "SELECT user_id, user_type, result_code FROM infra_api_access_log "
                "WHERE request_url = '/admin-api/system/oauth2/open/token' AND deleted = 0 "
                "ORDER BY id DESC LIMIT 1"
            )
            public_token_log = cursor.fetchone()
        assert machine_log == (
            machine_pk,
            UserTypeEnum.CLIENT.code,
            SecurityErrorCodes.DENIED.code,
        )
        assert public_token_log == (None, 0, 0)

        # 2. 写入同号管理员/会员/客户端及匿名日志行，覆盖分页、导出与按 ID 更新状态
        marker = f"iso-{suffix}"
        access_rows = [
            (
                f"acc-self-admin-{suffix}",
                int(self_uid),
                UserTypeEnum.ADMIN.code,
                f"/{marker}/self-admin",
            ),
            (
                f"acc-self-member-{suffix}",
                int(self_uid),
                UserTypeEnum.MEMBER.code,
                f"/{marker}/self-member",
            ),
            (
                f"acc-self-client-{suffix}",
                int(self_uid),
                UserTypeEnum.CLIENT.code,
                f"/{marker}/self-client",
            ),
            (f"acc-anon-{suffix}", None, 0, f"/{marker}/anon"),
            (
                f"acc-dept-admin-{suffix}",
                int(dept_uid),
                UserTypeEnum.ADMIN.code,
                f"/{marker}/dept-admin",
            ),
            (
                f"acc-dept-member-{suffix}",
                int(dept_uid),
                UserTypeEnum.MEMBER.code,
                f"/{marker}/dept-member",
            ),
            (
                f"acc-other-admin-{suffix}",
                int(other_uid),
                UserTypeEnum.ADMIN.code,
                f"/{marker}/other-admin",
            ),
        ]
        error_ids: dict[str, int] = {}
        with infra_database[2].cursor() as cursor:
            for trace_id, uid, utype, url in access_rows:
                cursor.execute(
                    "INSERT INTO infra_api_access_log "
                    "(trace_id, user_id, user_type, application_name, request_method, request_url, "
                    "request_params, response_body, user_ip, user_agent, operate_module, operate_name, "
                    "operate_type, begin_time, end_time, duration, result_code, result_msg, "
                    "creator, create_time, updater, update_time, deleted) "
                    "VALUES (%s, %s, %s, 'dushan-ai-native', 'GET', %s, NULL, NULL, '127.0.0.1', "
                    "'pytest', 'logger', 'query', 1, UTC_TIMESTAMP(), UTC_TIMESTAMP(), 1, 0, '', "
                    "'system', UTC_TIMESTAMP(), 'system', UTC_TIMESTAMP(), 0)",
                    (trace_id, uid, utype, url),
                )
                cursor.execute(
                    "INSERT INTO infra_api_error_log "
                    "(trace_id, user_id, user_type, application_name, request_method, request_url, "
                    "request_params, user_ip, user_agent, exception_time, exception_name, "
                    "exception_message, exception_root_cause_message, exception_stack_trace, "
                    "exception_class_name, exception_file_name, exception_method_name, "
                    "exception_line_number, process_status, process_time, process_user_id, "
                    "creator, create_time, updater, update_time, deleted) "
                    "VALUES (%s, %s, %s, 'dushan-ai-native', 'GET', %s, '{}', '127.0.0.1', 'pytest', "
                    "UTC_TIMESTAMP(), 'RuntimeError', 'boom', '', 'trace', 'builtins', 'x.py', 'f', "
                    "1, 0, NULL, NULL, 'system', UTC_TIMESTAMP(), 'system', UTC_TIMESTAMP(), 0)",
                    (trace_id, uid, utype, url),
                )
                error_ids[url] = int(cursor.lastrowid)

        # SELF 管理员：只能看到/导出/处理自己的管理员日志，同号会员与客户端均不可见且不可更新
        self_access = (
            await self_client.get(
                "/admin-api/infra/logger/api-access-log/page",
                params={"requestUrl": marker, "page": 1, "pageSize": 50},
            )
        ).json()
        assert self_access["code"] == 0, self_access
        assert [item["requestUrl"] for item in self_access["data"]["items"]] == [
            f"/{marker}/self-admin"
        ]

        for forbidden_type in (0, UserTypeEnum.MEMBER.code, UserTypeEnum.CLIENT.code):
            narrow = (
                await self_client.get(
                    "/admin-api/infra/logger/api-access-log/page",
                    params={
                        "requestUrl": marker,
                        "userType": forbidden_type,
                        "page": 1,
                        "pageSize": 50,
                    },
                )
            ).json()
            assert narrow["code"] == 0 and narrow["data"]["total"] == 0, narrow

        self_export = await self_client.get(
            "/admin-api/infra/logger/api-access-log/export-excel",
            params=[("requestUrl", marker), ("fields", "request_url"), ("fields", "user_type")],
        )
        assert self_export.status_code == 200
        assert _excel_data_rows(self_export.content) == [("管理员", f"/{marker}/self-admin")]

        for forbidden_url in (
            f"/{marker}/self-member",
            f"/{marker}/self-client",
            f"/{marker}/anon",
            f"/{marker}/dept-admin",
            f"/{marker}/other-admin",
        ):
            rejected = (
                await self_client.put(
                    "/admin-api/infra/logger/api-error-log/update-status",
                    params={"id": str(error_ids[forbidden_url]), "processStatus": 1},
                )
            ).json()
            assert rejected["code"] == ErrorCodeConstants.API_ERROR_LOG_NOT_FOUND.code, rejected

        own_updated = (
            await self_client.put(
                "/admin-api/infra/logger/api-error-log/update-status",
                params={"id": str(error_ids[f"/{marker}/self-admin"]), "processStatus": 1},
            )
        ).json()
        assert own_updated["code"] == 0 and own_updated["data"] is True, own_updated

        # DEPT_ONLY 管理员：可见同部门两名管理员日志，零会员/客户端/异部门记录
        dept_access = (
            await dept_client.get(
                "/admin-api/infra/logger/api-access-log/page",
                params={"requestUrl": marker, "page": 1, "pageSize": 50},
            )
        ).json()
        assert dept_access["code"] == 0, dept_access
        assert sorted(item["requestUrl"] for item in dept_access["data"]["items"]) == [
            f"/{marker}/dept-admin",
            f"/{marker}/self-admin",
        ]

        dept_err_export = await dept_client.get(
            "/admin-api/infra/logger/api-error-log/export-excel",
            params=[("requestUrl", marker), ("fields", "request_url"), ("fields", "user_type")],
        )
        assert dept_err_export.status_code == 200
        assert sorted(_excel_data_rows(dept_err_export.content)) == [
            ("管理员", f"/{marker}/dept-admin"),
            ("管理员", f"/{marker}/self-admin"),
        ]

        dept_member_reject = (
            await dept_client.put(
                "/admin-api/infra/logger/api-error-log/update-status",
                params={"id": str(error_ids[f"/{marker}/dept-member"]), "processStatus": 1},
            )
        ).json()
        assert dept_member_reject["code"] == ErrorCodeConstants.API_ERROR_LOG_NOT_FOUND.code, (
            dept_member_reject
        )

        # ALL（超管）：可见全部七条标记日志与机器客户端日志，且可处理会员错误日志
        all_access = (
            await admin_client.get(
                "/admin-api/infra/logger/api-access-log/page",
                params={"requestUrl": marker, "page": 1, "pageSize": 50},
            )
        ).json()
        assert all_access["code"] == 0 and all_access["data"]["total"] == len(access_rows), (
            all_access
        )

        all_client_logs = (
            await admin_client.get(
                "/admin-api/infra/logger/api-access-log/page",
                params={
                    "userId": str(machine_pk),
                    "userType": UserTypeEnum.CLIENT.code,
                    "page": 1,
                    "pageSize": 10,
                },
            )
        ).json()
        assert all_client_logs["code"] == 0 and all_client_logs["data"]["total"] >= 1, (
            all_client_logs
        )

        member_processed = (
            await admin_client.put(
                "/admin-api/infra/logger/api-error-log/update-status",
                params={"id": str(error_ids[f"/{marker}/self-member"]), "processStatus": 2},
            )
        ).json()
        assert member_processed["code"] == 0 and member_processed["data"] is True, member_processed


async def test_mysql_unknown_route_template_and_no_user_agent_login_audit(
    admin_client, infra_app, infra_database
):
    """真 MySQL/Redis：验证未知路由与路径参数路由仅记录模板/未匹配标记，以及无浏览器头登录与可空 UA 落库。"""
    suffix = uuid4().hex[:8]
    secret_segment = f"path-secret-{suffix}"
    username = f"noua{suffix}"
    password = f"NoUaPass!{suffix}9"

    async with asyncio.timeout(120):
        created = (
            await admin_client.post(
                "/admin-api/system/user/create",
                json={
                    "username": username,
                    "nickname": f"无浏览器头{suffix}",
                    "deptId": "10100000020002",
                    "password": password,
                },
            )
        ).json()
        assert created["code"] == 0, created

        async with AsyncClient(
            transport=ASGITransport(app=infra_app, raise_app_exceptions=False),
            base_url="http://testserver",
        ) as client:
            # 显式移除 httpx 默认 User-Agent 请求头，构造真正不含浏览器头的登录请求
            client.headers.pop("user-agent", None)
            login_resp = (
                await client.post(
                    "/admin-api/system/auth/login",
                    json={"username": username, "password": password},
                )
            ).json()
            assert login_resp["code"] == 0, login_resp
            token = login_resp["data"]["accessToken"]

            # 1. 未知路由（404）不得记录原始路径参数
            not_found = (
                await client.get(
                    f"/admin-api/infra/not-a-route/{secret_segment}",
                    headers={"Authorization": f"Bearer {token}"},
                )
            ).json()
            assert not_found["code"] == 404, not_found

            # 2. 带路径参数且未关闭访问日志的真实路由只记录模板，不含动态段原文
            invalid_device = (
                await client.delete(
                    f"/admin-api/system/user/profile/online-devices/{secret_segment}",
                    headers={"Authorization": f"Bearer {token}"},
                )
            ).json()
            assert invalid_device["code"] == 422, invalid_device

        with infra_database[2].cursor() as cursor:
            cursor.execute(
                "SELECT COUNT(*) FROM infra_api_access_log WHERE request_url LIKE %s",
                (f"%{secret_segment}%",),
            )
            assert cursor.fetchone()[0] == 0

            cursor.execute(
                "SELECT request_url, result_code FROM infra_api_access_log "
                "WHERE request_url IN ('<unmatched>', '/admin-api/system/user/profile/online-devices/{tokenId}') "
                "AND deleted = 0 ORDER BY id DESC LIMIT 10"
            )
            recorded_entries = {(row[0], row[1]) for row in cursor.fetchall()}
            assert ("<unmatched>", 404) in recorded_entries
            assert (
                "/admin-api/system/user/profile/online-devices/{tokenId}",
                422,
            ) in recorded_entries

            # 确认 system_login_log 既已记录本次登录，也允许直接写入 NULL user_agent
            cursor.execute(
                "SELECT user_agent FROM system_login_log WHERE username = %s ORDER BY id DESC LIMIT 1",
                (username,),
            )
            login_row = cursor.fetchone()
            assert login_row is not None and login_row[0] == ""

            cursor.execute(
                "INSERT INTO system_login_log "
                "(log_type, trace_id, user_id, user_type, username, result, user_ip, user_agent, "
                "creator, create_time, updater, update_time, deleted) "
                "VALUES (%s, %s, %s, 2, %s, 0, '127.0.0.1', NULL, 'system', UTC_TIMESTAMP(), "
                "'system', UTC_TIMESTAMP(), 0)",
                (
                    LoginLogTypeEnum.LOGIN_USERNAME.code,
                    f"null-ua-{suffix}",
                    int(created["data"]),
                    f"nullua{suffix}",
                ),
            )
            cursor.execute(
                "SELECT user_agent FROM system_login_log WHERE username = %s",
                (f"nullua{suffix}",),
            )
            assert cursor.fetchone() == (None,)

        login_page = (
            await admin_client.get(
                "/admin-api/system/logger/login-log/page",
                params={"username": f"nullua{suffix}", "page": 1, "pageSize": 10},
            )
        ).json()
        assert login_page["code"] == 0, login_page
        assert login_page["data"]["total"] == 1
        assert login_page["data"]["items"][0]["userAgent"] is None


async def test_mysql_non_encodable_object_and_error_log_template(infra_app, infra_database):
    """真 MySQL：不可编码对象与非字符串上游详情只返回受控错误且不调用 __str__/__repr__，错误与访问日志只落路由模板。"""
    suffix = uuid4().hex[:8]
    secret_segment = f"err-path-secret-{suffix}"
    opaque_secret = f"OPAQUE-MYSQL-SECRET-{suffix}"
    repr_calls: list[str] = []

    class OpaquePayload:
        __slots__ = ("_secret",)

        def __init__(self) -> None:
            self._secret = opaque_secret

        def __str__(self) -> str:
            repr_calls.append("str")
            return self._secret

        def __repr__(self) -> str:
            repr_calls.append("repr")
            return self._secret

    def _build_probe_app(*, debug: bool) -> FastAPI:
        app = FastAPI()
        app.router.route_class = WebRoute
        app.state.application_context = infra_app.state.application_context
        app.state.database = infra_app.state.database
        app.state.access_log_provider = infra_app.state.access_log_provider
        app.state.access_log_tasks = infra_app.state.access_log_tasks
        app.state.web_trusted_proxies = ()
        app.state.web_logging_owner = infra_app.state.web_logging_owner

        handler = GlobalExceptionHandler(
            debug=debug,
            error_recorder=infra_app.state.bootstrap.exception_handler.error_recorder,
        )
        handler.register(app)
        app.add_middleware(DatabaseMiddleware)
        app.add_middleware(
            WebExceptionMiddleware,
            handler=handler,
            owner=infra_app.state.web_logging_owner,
        )
        app.add_middleware(AccessLogMiddleware)
        app.add_middleware(DiContextMiddleware)
        app.add_middleware(RequestContextMiddleware, access_log_enabled=True)
        return app

    debug_probe_app = _build_probe_app(debug=True)
    prod_probe_app = _build_probe_app(debug=False)

    @debug_probe_app.get("/probe/non-encodable/{item_id}")
    async def non_encodable(item_id: str):
        raise BaseBusinessException(
            GlobalErrorCodeConstants.BAD_REQUEST,
            msg="业务错误",
            context={"opaque": OpaquePayload()},
        )

    @prod_probe_app.get("/probe/upstream/{item_id}")
    async def upstream_error(item_id: str):
        raise HTTPException(
            status_code=502,
            detail={"raw_body": opaque_secret},
        )

    @prod_probe_app.get("/probe/crash/{item_id}")
    async def crash(item_id: str):
        raise RuntimeError(f"internal-crash-{suffix}")

    async with asyncio.timeout(120):
        async with (
            AsyncClient(
                transport=ASGITransport(app=debug_probe_app, raise_app_exceptions=False),
                base_url="http://testserver",
            ) as debug_client,
            AsyncClient(
                transport=ASGITransport(app=prod_probe_app, raise_app_exceptions=False),
                base_url="http://testserver",
            ) as prod_client,
        ):
            opaque_resp = await debug_client.get(f"/probe/non-encodable/{secret_segment}")
            upstream_resp = await prod_client.get(f"/probe/upstream/{secret_segment}")
            crash_resp = await prod_client.get(f"/probe/crash/{secret_segment}")

    assert repr_calls == []
    assert opaque_resp.status_code == 200
    assert opaque_resp.json() == {
        "code": GlobalErrorCodeConstants.INTERNAL_SERVER_ERROR.code,
        "message": GlobalErrorCodeConstants.INTERNAL_SERVER_ERROR.description,
        "data": None,
        "error": None,
    }
    assert opaque_secret not in opaque_resp.text

    assert upstream_resp.status_code == 200
    assert upstream_resp.json()["code"] == GlobalErrorCodeConstants.BAD_GATEWAY.code
    assert upstream_resp.json()["message"] == GlobalErrorCodeConstants.BAD_GATEWAY.description
    assert opaque_secret not in upstream_resp.text

    assert crash_resp.status_code == 200
    assert crash_resp.json()["code"] == GlobalErrorCodeConstants.INTERNAL_SERVER_ERROR.code

    with infra_database[2].cursor() as cursor:
        cursor.execute(
            "SELECT COUNT(*) FROM infra_api_access_log WHERE request_url LIKE %s",
            (f"%{secret_segment}%",),
        )
        assert cursor.fetchone()[0] == 0
        cursor.execute(
            "SELECT COUNT(*) FROM infra_api_error_log WHERE request_url LIKE %s",
            (f"%{secret_segment}%",),
        )
        assert cursor.fetchone()[0] == 0

        cursor.execute(
            "SELECT request_url, result_code FROM infra_api_access_log "
            "WHERE request_url = '/probe/non-encodable/{item_id}' AND deleted = 0 "
            "ORDER BY id DESC LIMIT 1"
        )
        assert cursor.fetchone() == (
            "/probe/non-encodable/{item_id}",
            GlobalErrorCodeConstants.INTERNAL_SERVER_ERROR.code,
        )

        cursor.execute(
            "SELECT request_url FROM infra_api_error_log "
            "WHERE request_url IN ('/probe/upstream/{item_id}', '/probe/crash/{item_id}') "
            "AND deleted = 0"
        )
        error_urls = {row[0] for row in cursor.fetchall()}
        assert "/probe/upstream/{item_id}" in error_urls
        assert "/probe/crash/{item_id}" in error_urls
