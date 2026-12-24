import asyncio
import json
import os
import socket
from pathlib import Path
from uuid import uuid4

import pytest
import pytest_asyncio
import uvicorn
from httpx import AsyncClient
from websockets.asyncio.client import connect
from websockets.exceptions import InvalidStatus

from fixtures.config_factory import ConfigFactory
from fixtures.resource_ownership import ensure_within_controlled_temp

pytestmark = pytest.mark.asyncio(loop_scope="module")
ORIGIN = os.environ.get("DUSHAN_NOTIFICATION_ORIGIN", "http://notification.test")
_protocol_test_failed = False


@pytest.fixture(scope="module")
def system_allowed_origins():
    return ["http://testserver", ORIGIN]


@pytest.fixture(scope="module", autouse=True)
def enable_notification_socket():
    original = ConfigFactory.values

    def values():
        data = original()
        data["config"]["models"]["websocket"].update(
            enabled=True,
            transport="redis",
            signing_secret=uuid4().hex + uuid4().hex,
            allowed_origins=[ORIGIN],
        )
        return data

    with pytest.MonkeyPatch.context() as patch:
        patch.setattr(ConfigFactory, "values", staticmethod(values))
        yield


@pytest_asyncio.fixture(scope="module", loop_scope="module")
async def notification_server(system_app):
    listener = socket.socket()
    listener.bind(("127.0.0.1", 0))
    port = listener.getsockname()[1]
    server = uvicorn.Server(
        uvicorn.Config(
            system_app,
            host="127.0.0.1",
            port=port,
            lifespan="off",
            log_level="warning",
            access_log=False,
        )
    )
    task = asyncio.create_task(server.serve(sockets=[listener]))
    try:
        for _ in range(100):
            if server.started:
                break
            if task.done():
                await task
            await asyncio.sleep(0.05)
        assert server.started
        yield f"http://127.0.0.1:{port}"
    finally:
        server.should_exit = True
        await asyncio.wait_for(task, timeout=15)
        listener.close()


async def login(client, username: str, password: str):
    result = (
        await client.post(
            "/admin-api/system/auth/login",
            json={"username": username, "password": password},
        )
    ).json()
    assert result["code"] == 0, result
    client.headers["Authorization"] = "Bearer " + result["data"]["accessToken"]


async def ticket(client):
    result = (
        await client.post("/admin-api/system/auth/websocket-ticket", json={"audience": "system"})
    ).json()
    assert result["code"] == 0, result
    return result["data"]


async def test_socket_ticket_is_single_use(admin_client, system_app):
    from framework.starter_cache.public import CacheHandler
    from framework.starter_security.public import (
        OpaqueToken,
        SecurityException,
        SecurityRealm,
        SecurityService,
    )
    from module_system.dal.cache.system_cache_key_constants import SystemCacheKeyConstants
    from module_system.service.oauth2.oauth2_token_service import OAuth2TokenService

    application = system_app.state.application_context
    issued = [await ticket(admin_client) for _ in range(4)]
    with application.execution(), system_app.state.database.scope():
        service = application.container.get(OAuth2TokenService)
        app_id = application.container.get(SecurityService).settings.application_id

        async def consume(value, *, app=app_id, domain="admin", audience="system"):
            return await service.consume_socket_ticket(
                value, application_id=app, domain=domain, audience=audience
            )

        results = await asyncio.gather(
            consume(issued[0]), consume(issued[0]), return_exceptions=True
        )
        denied = [result for result in results if isinstance(result, SecurityException)]
        assert len(denied) == 1
        identity = next(result for result in results if result is not denied[0])
        assert identity.domain == "admin" and identity.realm is SecurityRealm.ACCOUNT

        old_ticket = OpaqueToken.generate()
        await application.container.get(CacheHandler).set(
            SystemCacheKeyConstants.WEBSOCKET_TICKET,
            OpaqueToken.digest(old_ticket),
            {"digest": identity.token_digest, "application_id": app_id, "domain": "admin"},
        )
        with pytest.raises(SecurityException):
            await consume(old_ticket)

        for value, forged in zip(
            issued[1:], ({"audience": "infra"}, {"domain": "member"}, {"app": "other"}), strict=True
        ):
            with pytest.raises(SecurityException):
                await consume(value, **forged)
            with pytest.raises(SecurityException):
                await consume(value)


async def test_notice_routes_ticket_delivery_and_unread(notification_server, system_app):
    global _protocol_test_failed
    _protocol_test_failed = False
    try:
        await _run_notice_routes_ticket_delivery_and_unread(notification_server, system_app)
    except BaseException:
        _protocol_test_failed = True
        raise


async def _run_notice_routes_ticket_delivery_and_unread(notification_server, system_app):
    async with AsyncClient(base_url=notification_server, timeout=10) as client:
        await login(
            client,
            system_app.state.test_credentials["admin_username"],
            system_app.state.test_credentials["admin_password"],
        )
        page = (
            await client.get(
                "/admin-api/system/notification/page", params={"page": 1, "pageSize": 20}
            )
        ).json()
        assert page["code"] == 0
        assert (await client.get("/admin-api/system/notification/notice/page")).json()[
            "code"
        ] == 404
        user = (await client.get("/admin-api/system/auth/get-permission-info")).json()["data"][
            "user"
        ]
        created = (
            await client.post(
                "/admin-api/system/notification/create",
                json={
                    "title": "实时通知集成验证",
                    "content": "仅发送到独立测试账号",
                    "type": 1,
                    "userType": 2,
                    "channels": ["INTERNAL"],
                    "status": 1,
                    "publisher": "测试",
                },
            )
        ).json()
        assert created["code"] == 0, created
        notice_id = created["data"]
        assert isinstance(notice_id, str)
        ws_base = notification_server.replace("http://", "ws://") + "/api/ws"
        one_use = await ticket(client)
        address = f"{ws_base}?audience=system&ticket={one_use}"
        with pytest.raises(InvalidStatus) as rejected:
            async with connect(address, origin="http://untrusted.test"):
                pytest.fail("错误 Origin 不应接受")
        assert rejected.value.response.status_code == 403
        async with connect(address, origin=ORIGIN) as ws:
            connected = json.loads(await asyncio.wait_for(ws.recv(), timeout=5))
            assert connected["type"] == "connect"
            await ws.send(json.dumps({"type": "ping", "requestId": "heartbeat-check"}))
            pong = json.loads(await asyncio.wait_for(ws.recv(), timeout=5))
            assert pong["type"] == "pong"
            pushed = (
                await client.post(
                    "/admin-api/system/notification/push-targets",
                    json={
                        "id": notice_id,
                        "userIds": [user["id"]],
                    },
                )
            ).json()
            assert pushed["code"] == 0, pushed
            frame = json.loads(await asyncio.wait_for(ws.recv(), timeout=5))
            assert frame["type"] == "notification"
            assert set(frame["payload"]) == {"messageId"}
            assert frame["requestId"]
            message_id = frame["payload"]["messageId"]
            assert isinstance(message_id, str)
        with pytest.raises(InvalidStatus):
            async with connect(address, origin=ORIGIN):
                pytest.fail("票据不可重复消费")
        items = (await client.get("/admin-api/system/notification/message/get-unread-list")).json()
        assert items["code"] == 0, items
        assert any(
            item["id"] == message_id and item["noticeTitle"] == "实时通知集成验证"
            for item in items["data"]
        )
        assert items["data"][0]["publisherInfo"]["id"] == user["id"]
        logs = (
            await client.get(
                "/admin-api/system/notification/log/page", params={"page": 1, "pageSize": 20}
            )
        ).json()
        assert logs["code"] == 0, logs
        assert logs["data"]["items"][0]["publisherInfo"]["id"] == user["id"]
        assert (await client.get("/admin-api/system/notification/message/get-unread-count")).json()[
            "data"
        ] == 1
        async with connect(
            f"{ws_base}?audience=system&ticket={await ticket(client)}", origin=ORIGIN
        ):
            refreshed = (
                await client.get("/admin-api/system/notification/message/get-unread-list")
            ).json()
            assert refreshed["data"][0]["id"] == message_id
        read = (
            await client.put(
                "/admin-api/system/notification/message/update-read", json={"ids": [message_id]}
            )
        ).json()
        assert read["code"] == 0, read
        assert (await client.get("/admin-api/system/notification/message/get-unread-count")).json()[
            "data"
        ] == 0


def prepare_notification_browser_session(
    case_file_raw: str,
    *,
    backend_url: str,
    origin: str,
    admin_username: str,
    admin_password: str,
    repo_root: Path | None = None,
) -> tuple[Path, Path, str]:
    """在受控临时目录内为本轮浏览器验收写入唯一会话描述，拒绝残留结果文件。"""
    if not isinstance(case_file_raw, str) or not case_file_raw.strip():
        raise ValueError("DUSHAN_NOTIFICATION_BROWSER_CASE 不能为空")
    path = ensure_within_controlled_temp(
        Path(case_file_raw.strip()),
        repo_root=repo_root,
        label="DUSHAN_NOTIFICATION_BROWSER_CASE",
    )
    if path.exists():
        raise FileExistsError(f"浏览器验收会话文件已存在，拒绝复用旧目录：{path}")
    result_path = path.with_name("browser-result.json")
    if result_path.exists():
        raise FileExistsError(f"目录中残留历史 browser-result.json，拒绝直接采信：{result_path}")
    run_id = uuid4().hex
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(
        json.dumps(
            {
                "runId": run_id,
                "backendUrl": backend_url,
                "origin": origin,
                "adminUsername": admin_username,
                "adminPassword": admin_password,
            }
        ),
        encoding="utf-8",
    )
    path.chmod(0o600)
    return path, result_path, run_id


def verify_notification_browser_result(
    result_path: Path,
    *,
    expected_run_id: str,
    expected_backend_url: str,
    expected_origin: str,
) -> dict:
    """校验浏览器验收结果绑定到本轮会话，且结果明确通过。"""
    payload = json.loads(result_path.read_text(encoding="utf-8"))
    assert isinstance(payload, dict), "browser-result.json 必须为 JSON 对象"
    assert "runId" in payload and payload["runId"] == expected_run_id, (
        f"browser-result.json runId 不匹配：期望 {expected_run_id}"
    )
    assert "backendUrl" in payload and payload["backendUrl"] == expected_backend_url, (
        "browser-result.json backendUrl 与本轮隔离服务不符"
    )
    assert "origin" in payload and payload["origin"] == expected_origin, (
        "browser-result.json origin 与本轮验收站点不符"
    )
    assert "passed" in payload and payload["passed"] is True, f"浏览器验收未通过：{payload}"
    return payload


async def test_live_browser_window(notification_server, system_app):
    """显式指定浏览器验收文件时保留隔离服务，供外部浏览器完成真实链路。"""
    if "DUSHAN_NOTIFICATION_BROWSER_CASE" not in os.environ:
        pytest.skip("未配置外部浏览器验收会话")
    if _protocol_test_failed:
        pytest.skip("先修复同模块后端协议用例，再启动浏览器验收")
    _, result_path, run_id = prepare_notification_browser_session(
        os.environ["DUSHAN_NOTIFICATION_BROWSER_CASE"],
        backend_url=notification_server,
        origin=ORIGIN,
        admin_username=system_app.state.test_credentials["admin_username"],
        admin_password=system_app.state.test_credentials["admin_password"],
    )
    try:
        async with asyncio.timeout(600):
            while not result_path.exists():
                await asyncio.sleep(0.5)
    except TimeoutError:
        pytest.fail("浏览器验收未在 10 分钟内结束；保留证据并关闭测试服务")
    verify_notification_browser_result(
        result_path,
        expected_run_id=run_id,
        expected_backend_url=notification_server,
        expected_origin=ORIGIN,
    )


async def test_notification_browser_session_rejects_stale_result_and_run_mismatch(tmp_path):
    """验证实时通知浏览器宿主拒绝历史残留结果文件、错 runId 与越界路径。"""
    from fixtures.resource_ownership import ResourceOwnershipError

    temp_root = tmp_path / "Temp"
    session_dir = temp_root / "notify-run-01"
    session_dir.mkdir(parents=True)

    with pytest.raises(ResourceOwnershipError):
        prepare_notification_browser_session(
            str(tmp_path / "outside/case.json"),
            backend_url="http://127.0.0.1:18080",
            origin=ORIGIN,
            admin_username="admin",
            admin_password="secret",
            repo_root=tmp_path,
        )

    with pytest.raises(ValueError, match="不能为空"):
        prepare_notification_browser_session(
            "   ",
            backend_url="http://127.0.0.1:18080",
            origin=ORIGIN,
            admin_username="admin",
            admin_password="secret",
            repo_root=tmp_path,
        )

    stale_result = session_dir / "browser-result.json"
    stale_result.write_text(json.dumps({"passed": True}), encoding="utf-8")
    with pytest.raises(FileExistsError, match="browser-result.json"):
        prepare_notification_browser_session(
            str(session_dir / "case.json"),
            backend_url="http://127.0.0.1:18080",
            origin=ORIGIN,
            admin_username="admin",
            admin_password="secret",
            repo_root=tmp_path,
        )
    stale_result.unlink()

    case_path, result_path, run_id = prepare_notification_browser_session(
        str(session_dir / "case.json"),
        backend_url="http://127.0.0.1:18080",
        origin=ORIGIN,
        admin_username="admin",
        admin_password="secret",
        repo_root=tmp_path,
    )
    written = json.loads(case_path.read_text(encoding="utf-8"))
    assert written["runId"] == run_id

    for bad_payload in (
        {"passed": True, "backendUrl": "http://127.0.0.1:18080", "origin": ORIGIN},
        {
            "runId": "stale-run-id",
            "passed": True,
            "backendUrl": "http://127.0.0.1:18080",
            "origin": ORIGIN,
        },
        {
            "runId": run_id,
            "passed": True,
            "backendUrl": "http://127.0.0.1:19999",
            "origin": ORIGIN,
        },
        {
            "runId": run_id,
            "passed": False,
            "backendUrl": "http://127.0.0.1:18080",
            "origin": ORIGIN,
        },
    ):
        result_path.write_text(json.dumps(bad_payload), encoding="utf-8")
        with pytest.raises(AssertionError):
            verify_notification_browser_result(
                result_path,
                expected_run_id=run_id,
                expected_backend_url="http://127.0.0.1:18080",
                expected_origin=ORIGIN,
            )

    result_path.write_text(
        json.dumps(
            {
                "runId": run_id,
                "passed": True,
                "backendUrl": "http://127.0.0.1:18080",
                "origin": ORIGIN,
            }
        ),
        encoding="utf-8",
    )
    verified = verify_notification_browser_result(
        result_path,
        expected_run_id=run_id,
        expected_backend_url="http://127.0.0.1:18080",
        expected_origin=ORIGIN,
    )
    assert verified["passed"] is True
