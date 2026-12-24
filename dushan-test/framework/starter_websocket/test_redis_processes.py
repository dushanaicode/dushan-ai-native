import asyncio
import json
import time
from uuid import uuid4

import pytest
from websockets.asyncio.client import connect
from websockets.exceptions import ConnectionClosed

from starter_websocket.conftest import ORIGIN


@pytest.mark.parametrize("ws_engine", ["uvicorn", "granian"], indirect=True)
@pytest.mark.parametrize(
    "ws_options", [{"transport": "redis", "transport_restart_seconds": 0.05}], indirect=True
)
async def test_two_process_delivery_online_and_active_invalidation(socket_case):
    case = socket_case
    peer = await case.peer()
    one_state, two_state = await case.state(), await peer.state()
    assert one_state["pid"] != two_state["pid"]
    assert one_state["runtime"]["instance_id"] != two_state["runtime"]["instance_id"]
    async with (
        connect(case.url(await case.ticket()), origin=ORIGIN, proxy=None) as one,
        connect(peer.url(await peer.ticket()), origin=ORIGIN, proxy=None) as two,
    ):
        first = json.loads(await one.recv())["payload"]["clientId"]
        second = json.loads(await two.recv())["payload"]["clientId"]
        for target, expected in (
            ({"kind": "audience"}, [first, second]),
            ({"kind": "member", "member_id": case.identity.account_id}, [first, second]),
            ({"kind": "member", "member_id": "other"}, []),
            ({"kind": "client", "client_id": second}, [second]),
        ):
            online = await case.http.post(
                "/api/ws-test/online", json={"audience": "test", **target}
            )
            assert sorted(item["client_id"] for item in online.json()) == sorted(expected)
        sent = await case.http.post(
            "/api/ws-test/send",
            json={
                "target": {"kind": "client", "audience": "test", "client_id": second},
                "message": {"type": "echo", "payload": {"text": "remote"}},
            },
        )
        assert sent.json()["transport"] == "redis" and sent.json()["accepted"] == 2
        assert json.loads(await two.recv())["payload"] == {"text": "remote"}
        await case.http.post(
            "/api/ws-test/send",
            json={
                "target": {"kind": "audience", "audience": "test"},
                "message": {"type": "echo", "payload": {"text": "all"}},
            },
        )
        assert json.loads(await one.recv())["payload"] == {"text": "all"}
        assert json.loads(await two.recv())["payload"] == {"text": "all"}
        await case.http.post("/api/ws-test/invalidate", json={"family_id": case.identity.family_id})
        for websocket in (one, two):
            with pytest.raises(ConnectionClosed) as closed:
                async with asyncio.timeout(3):
                    await websocket.recv()
            assert closed.value.rcvd.code == 4001
    await case.wait_state(lambda value: value["runtime"]["connections"] == 0)
    await peer.wait_state(lambda value: value["runtime"]["connections"] == 0)
    assert (
        await case.http.post("/api/ws-test/online", json={"kind": "audience", "audience": "test"})
    ).json() == []


@pytest.mark.parametrize(
    "ws_options", [{"transport": "redis", "transport_restart_seconds": 0.05}], indirect=True
)
async def test_tampered_envelope_and_subscription_recovery(socket_case):
    case = socket_case
    peer = await case.peer("granian")
    async with connect(peer.url(await peer.ticket()), origin=ORIGIN, proxy=None) as websocket:
        client_id = json.loads(await websocket.recv())["payload"]["clientId"]
        state = await peer.state()
        forged = {
            "version": 1,
            "id": uuid4().hex,
            "instance": uuid4().hex,
            "action": "deliver",
            "target": {"kind": "client", "audience": "test", "client_id": client_id},
            "message": {"type": "echo", "payload": {"text": "forged"}, "timestamp": 0},
            "family_id": None,
            "issued_at": time.time(),
            "signature": "0" * 64,
        }
        await case.redis.publish(state["online_prefix"] + ":broadcast", json.dumps(forged))
        await peer.wait_state(lambda value: value["runtime"]["rejected_envelopes"] == 1)
        await peer.http.post("/api/ws-test/drop-subscription")
        await peer.wait_state(lambda value: value["runtime"]["subscription_reconnects"] >= 1)
        result = await case.http.post(
            "/api/ws-test/send",
            json={
                "target": {"kind": "client", "audience": "test", "client_id": client_id},
                "message": {"type": "echo", "payload": {"text": "after-recovery"}},
            },
        )
        assert result.status_code == 200
        assert json.loads(await websocket.recv())["payload"] == {"text": "after-recovery"}


@pytest.mark.parametrize("ws_options", [{"transport": "redis"}], indirect=True)
async def test_process_death_and_expired_instance_are_not_permanently_online(socket_case):
    case = socket_case
    peer = await case.peer()
    async with (
        connect(case.url(await case.ticket()), origin=ORIGIN, proxy=None) as one,
        connect(peer.url(await peer.ticket()), origin=ORIGIN, proxy=None) as two,
    ):
        live = json.loads(await one.recv())["payload"]["clientId"]
        dead = json.loads(await two.recv())["payload"]["clientId"]
        before = await peer.state()
        await peer.crash()
        with pytest.raises(ConnectionClosed):
            await two.recv()
        prefix, instance = before["online_prefix"], before["runtime"]["instance_id"]
        # 真实 Redis 的到期边界直接推进，避免长 sleep。
        await case.redis.pexpire(prefix + ":instance:" + instance, 0)
        await case.redis.zadd(prefix + ":instances", {instance: time.time() - 1})
        result = await case.http.post(
            "/api/ws-test/online", json={"kind": "audience", "audience": "test"}
        )
        assert [item["client_id"] for item in result.json()] == [live]
        assert dead != live


async def test_live_redis_cross_domain_same_id_and_extra_capability_isolation(
    ws_redis_port, config_dir, module_package
):
    from datetime import UTC, datetime, timedelta

    from framework.starter_security.core.opaque_token import OpaqueToken
    from framework.starter_security.definitions.enums.security_realm import SecurityRealm
    from framework.starter_security.model.login_session import LoginSession
    from framework.starter_web.routing.route_policy import RoutePolicy
    from framework.starter_websocket.core.websocket_service import WebSocketService
    from framework.starter_websocket.definitions.constants.websocket_error_codes import (
        WebSocketErrorCodes,
    )
    from framework.starter_websocket.definitions.enums.socket_target_kind import SocketTargetKind
    from framework.starter_websocket.exception.websocket_exception import WebSocketException
    from framework.starter_websocket.model.online_connection import OnlineConnection
    from framework.starter_websocket.model.socket_message import SocketMessage
    from framework.starter_websocket.model.socket_target import SocketTarget
    from server.starter_server import StarterServer

    suffix = uuid4().hex[:10]
    package = "ws_domain_live_" + suffix
    source = """
from datetime import UTC, datetime, timedelta
from pydantic import BaseModel
from framework.starter_di.decorators.components import service
from framework.starter_security.definitions.constants.security_error_codes import SecurityErrorCodes
from framework.starter_security.definitions.enums.security_realm import SecurityRealm
from framework.starter_security.exception.security_exception import SecurityException
from framework.starter_security.model.permission_snapshot import PermissionSnapshot
from framework.starter_security.model.workload_identity import WorkloadIdentity
from framework.starter_security.spi.permission_provider import PermissionProvider
from framework.starter_security.spi.token_provider import TokenProvider
from framework.starter_security.spi.workload_provider import WorkloadProvider
from framework.starter_web.routing.route_policy import RoutePolicy
from framework.starter_websocket.decorators.socket_audience import socket_audience
from framework.starter_websocket.decorators.socket_event import socket_event
from framework.starter_websocket.model.audience_definition import AudienceDefinition
from framework.starter_websocket.model.event_definition import EventDefinition
from framework.starter_websocket.spi.websocket_ticket_provider import WebSocketTicketProvider

class NoticePayload(BaseModel):
    text: str

@socket_audience(
    AudienceDefinition(
        key="admin-room",
        policy=RoutePolicy(realm=SecurityRealm.ACCOUNT, domain="admin"),
        send_policy=RoutePolicy(realm=SecurityRealm.ACCOUNT, domain="admin", permissions=("send",)),
        workload_capability="ws:admin-room",
        allow_global_targets=True,
    )
)
class AdminRoomAudience:
    pass

@socket_event(
    EventDefinition(
        audience="admin-room",
        type="notice",
        payload=NoticePayload,
        policy=RoutePolicy(realm=SecurityRealm.ACCOUNT, domain="admin"),
        projector=None,
    )
)
class AdminNoticeEvent:
    pass

@service
class SessionStore:
    def __init__(self):
        self.sessions = {}

@service(interface=TokenProvider)
class MemoryTokens(TokenProvider):
    def __init__(self, store: SessionStore):
        self.store = store
    async def resolve(self, digest, *, application_id, domain):
        session = self.store.sessions.get((domain, digest))
        return session
    async def revoke(self, identity):
        self.store.sessions.pop((identity.domain, identity.token_digest), None)

@service(interface=PermissionProvider)
class MemoryPermissions(PermissionProvider):
    async def snapshot(self, identity, *, binding):
        return PermissionSnapshot(
            binding=binding,
            revision=identity.authorization_revision,
            permissions=identity.scopes,
            roles=frozenset(),
        )

@service(interface=WorkloadProvider)
class MultiCapWorkloads(WorkloadProvider):
    async def authenticate(self, source, *, application_id, domain, capability):
        if source != "shared-worker":
            raise SecurityException(SecurityErrorCodes.DENIED)
        return WorkloadIdentity(
            application_id=application_id,
            domain=domain,
            service_id="shared-worker",
            audience=source,
            capabilities=frozenset({"ws:admin-room", "ws:extra"}),
            expires_at=datetime.now(UTC) + timedelta(minutes=5),
        )

@service(interface=WebSocketTicketProvider)
class UnusedTickets(WebSocketTicketProvider):
    async def consume(self, ticket, *, application_id, domain, audience):
        raise SecurityException(SecurityErrorCodes.INVALID)
"""
    module_package(package, name=package, scan_roots=(".",), files={"components.py": source})
    app = StarterServer.create_app(
        base_dir=config_dir(
            {
                "banner": {"enabled": False},
                "modules": {"packages": ["framework", package], "enabled": ["framework", package]},
                "config": {
                    "models": {
                        "cache": {"enabled": True, "port": ws_redis_port},
                        "security": {
                            "enabled": True,
                            "domains": ["admin", "member"],
                            "default_domain": "admin",
                            "permission_cache_enabled": False,
                        },
                        "websocket": {
                            "enabled": True,
                            "transport": "redis",
                            "namespace": "ws-live-" + suffix,
                            "allowed_origins": [ORIGIN],
                            "signing_secret": "test-only-signing-secret-0123456789",
                        },
                    }
                },
            }
        ),
        environ={},
    )
    async with app.router.lifespan_context(app):
        application = app.state.application_context
        security = app.state.security
        ws_runtime = app.state.websocket
        with application.execution():
            ws_service = application.container.get(WebSocketService)
            import importlib

            mod = importlib.import_module(package + ".components")
            store = application.container.get(mod.SessionStore)

            admin_token = OpaqueToken.generate()
            member_token = OpaqueToken.generate()
            expires = datetime.now(UTC) + timedelta(minutes=5)
            admin_session = LoginSession(
                application_id=security.settings.application_id,
                domain="admin",
                token_digest=OpaqueToken.digest(admin_token),
                session_id=uuid4().hex,
                family_id=uuid4().hex,
                realm=SecurityRealm.ACCOUNT,
                account_id="1001",
                dept_id="d1",
                expires_at=expires,
                revoked=False,
                account_enabled=True,
                credential_revision=1,
                current_credential_revision=1,
                authorization_revision="1",
                scopes=frozenset({"send"}),
            )
            member_session = admin_session.model_copy(
                update={
                    "domain": "member",
                    "token_digest": OpaqueToken.digest(member_token),
                    "session_id": uuid4().hex,
                    "family_id": uuid4().hex,
                }
            )
            store.sessions[("admin", admin_session.token_digest)] = admin_session
            store.sessions[("member", member_session.token_digest)] = member_session

            client_id = uuid4().hex
            online_conn = OnlineConnection(
                client_id=client_id,
                instance=ws_runtime.instance,
                audience="admin-room",
                member_id="1001",
            )
            await ws_runtime.call(ws_runtime.online.add(online_conn))

            targets = (
                SocketTarget(kind=SocketTargetKind.AUDIENCE, audience="admin-room"),
                SocketTarget(kind=SocketTargetKind.MEMBER, audience="admin-room", member_id="1001"),
                SocketTarget(
                    kind=SocketTargetKind.CLIENT, audience="admin-room", client_id=client_id
                ),
            )
            message = SocketMessage(type="notice", payload={"text": "hello"})

            # 1. 异域同编号（member 账号 1001）对整组、成员、连接三种目标均被拒绝
            async with security.authorized(member_token, RoutePolicy(domain="member")):
                assert (
                    await security.allowed_policies(
                        {"admin_notice": RoutePolicy(realm=SecurityRealm.ACCOUNT, domain="admin")}
                    )
                    == frozenset()
                )
                for target in targets:
                    with pytest.raises(WebSocketException) as caught:
                        await ws_service.online(target)
                    assert caught.value.error_code is WebSocketErrorCodes.POLICY
                    with pytest.raises(WebSocketException) as caught:
                        await ws_service.send(target, message)
                    assert caught.value.error_code is WebSocketErrorCodes.POLICY

            # 2. 异域工作负载即使持有相同能力，对三种目标均被拒绝
            async with security.authorized_workload(
                "shared-worker", capability="ws:admin-room", domain="member"
            ):
                for target in targets:
                    with pytest.raises(WebSocketException) as caught:
                        await ws_service.online(target)
                    assert caught.value.error_code is WebSocketErrorCodes.POLICY
                    with pytest.raises(WebSocketException) as caught:
                        await ws_service.send(target, message)
                    assert caught.value.error_code is WebSocketErrorCodes.POLICY

            # 3. 同域本地工作负载只获请求能力（ws:extra），不携带来源额外能力（ws:admin-room）
            async with security.authorized_workload(
                "shared-worker", capability="ws:extra", domain="admin"
            ) as narrowed:
                assert narrowed.capabilities == frozenset({"ws:extra"})
                for target in targets:
                    with pytest.raises(WebSocketException) as caught:
                        await ws_service.online(target)
                    assert caught.value.error_code is WebSocketErrorCodes.POLICY
                    with pytest.raises(WebSocketException) as caught:
                        await ws_service.send(target, message)
                    assert caught.value.error_code is WebSocketErrorCodes.POLICY

            # 4. 同域同能力工作负载在真实 Redis 路径正常查询和发送
            async with security.authorized_workload(
                "shared-worker", capability="ws:admin-room", domain="admin"
            ):
                for target in targets:
                    found = await ws_service.online(target)
                    assert [item.client_id for item in found] == [client_id]
                    receipt = await ws_service.send(target, message)
                    assert receipt.transport == "redis"
