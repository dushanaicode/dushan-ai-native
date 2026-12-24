from types import SimpleNamespace
from unittest.mock import AsyncMock, Mock

import pytest

from framework.starter_security.definitions.enums.security_realm import SecurityRealm
from framework.starter_web.routing.route_policy import RoutePolicy
from framework.starter_websocket.core.online_registry import OnlineRegistry
from framework.starter_websocket.core.socket_codec import SocketCodec
from framework.starter_websocket.core.websocket_service import WebSocketService
from framework.starter_websocket.definitions.constants.websocket_error_codes import (
    WebSocketErrorCodes,
)
from framework.starter_websocket.definitions.enums.socket_target_kind import SocketTargetKind
from framework.starter_websocket.exception.websocket_exception import WebSocketException
from framework.starter_websocket.model.audience_definition import AudienceDefinition
from framework.starter_websocket.model.online_connection import OnlineConnection
from framework.starter_websocket.model.socket_message import SocketMessage
from framework.starter_websocket.model.socket_target import SocketTarget

pytestmark = pytest.mark.unit

QUERY = "infra:websocket:query"
SEND = "infra:websocket:send"
CAPABILITY = "websocket:dispatch"
AUDIENCE = SocketTarget(kind=SocketTargetKind.AUDIENCE, audience="infra")
MEMBER = SocketTarget(kind=SocketTargetKind.MEMBER, audience="infra", member_id="reader")
CLIENT = SocketTarget(kind=SocketTargetKind.CLIENT, audience="infra", client_id=f"{1:032x}")


def make_service(
    *,
    permissions=(),
    identity=None,
    workload=None,
    capability=None,
    global_targets=False,
    query_permissions=(QUERY,),
    access_domain=None,
    send_domain=None,
):
    audience = AudienceDefinition(
        key="infra",
        policy=RoutePolicy(
            permissions=query_permissions,
            realm=SecurityRealm.ACCOUNT,
            domain=access_domain,
        ),
        send_policy=RoutePolicy(
            permissions=(SEND,), realm=SecurityRealm.ACCOUNT, domain=send_domain
        ),
        workload_capability=capability,
        allow_global_targets=global_targets,
    )

    async def allowed_policies(policies):
        return frozenset(
            key for key, policy in policies.items() if set(policy.permissions).issubset(permissions)
        )

    service = WebSocketService()
    service.runtime = SimpleNamespace(
        accepting=True,
        instance="1" * 32,
        application=SimpleNamespace(
            container=SimpleNamespace(
                get=Mock(return_value=SimpleNamespace(default_domain="admin"))
            )
        ),
        security=SimpleNamespace(
            context=SimpleNamespace(current=lambda: identity, current_workload=lambda: workload),
            allowed_policies=AsyncMock(side_effect=allowed_policies),
        ),
        registry=SimpleNamespace(
            audience=lambda key: audience,
            event_payload=Mock(return_value=SimpleNamespace(model_dump=lambda **kwargs: {})),
        ),
        codec=SocketCodec(SimpleNamespace(max_message_bytes=4096)),
        transport=None,
        receive_delivery=Mock(return_value=1),
        online=SimpleNamespace(query=AsyncMock(return_value=())),
        call=lambda operation: operation,
        connections={},
        matches=OnlineRegistry.matches,
    )
    return service


async def invoke(service, operation, target):
    if operation == "online":
        return await service.online(target)
    return await service.send(target, SocketMessage(type="status"))


async def assert_denied(service, operation, target):
    with pytest.raises(WebSocketException) as caught:
        await invoke(service, operation, target)
    assert caught.value.error_code is WebSocketErrorCodes.POLICY
    service.runtime.online.query.assert_not_called()
    service.runtime.registry.event_payload.assert_not_called()
    service.runtime.receive_delivery.assert_not_called()


@pytest.mark.parametrize("target,indices", [(AUDIENCE, (0, 1)), (MEMBER, (0,)), (CLIENT, (1,))])
async def test_query_permission_lists_only_active_matching_connections(target, indices):
    identity = SimpleNamespace(domain="admin", account_id="reader")
    service = make_service(permissions={QUERY}, identity=identity)
    service.runtime.online = None
    connections = []
    for index, (audience, member, phase) in enumerate(
        (
            ("infra", "reader", "active"),
            ("infra", "sender", "active"),
            ("infra", "reader", "closing"),
            ("other", "reader", "active"),
        )
    ):
        info = OnlineConnection(
            client_id=f"{index:032x}",
            instance="1" * 32,
            audience=audience,
            member_id=member,
        )
        connections.append(info)
        service.runtime.connections[info.client_id] = SimpleNamespace(information=info, phase=phase)

    assert await service.online(target) == tuple(connections[i] for i in indices)


@pytest.mark.parametrize("operation,permission", [("send", QUERY), ("online", SEND)])
async def test_query_and_send_permissions_are_independent(operation, permission):
    identity = SimpleNamespace(domain="admin", account_id="reader")
    service = make_service(permissions={permission}, identity=identity)
    await assert_denied(service, operation, AUDIENCE)
    if permission == SEND:
        await invoke(service, "send", AUDIENCE)
        service.runtime.receive_delivery.assert_called_once()
    else:
        await invoke(service, "online", AUDIENCE)
        service.runtime.online.query.assert_awaited_once_with(AUDIENCE)


@pytest.mark.parametrize("policy_domain,domain", [(None, "admin"), ("member", "member")])
async def test_same_domain_audience_query_and_send(policy_domain, domain):
    service = make_service(
        permissions={SEND},
        query_permissions=(),
        identity=SimpleNamespace(domain=domain, account_id="sender"),
        access_domain=policy_domain,
        send_domain=policy_domain,
    )
    await invoke(service, "online", AUDIENCE)
    service.runtime.online.query.assert_awaited_once_with(AUDIENCE)
    service.runtime.receive_delivery.assert_not_called()
    await invoke(service, "send", AUDIENCE)
    service.runtime.receive_delivery.assert_called_once()
    delivery = service.runtime.receive_delivery.call_args.args[0]
    assert delivery.target == AUDIENCE and delivery.message.sender_id == "sender"


@pytest.mark.parametrize("operation", ["online", "send"])
async def test_other_domain_cannot_access_audience_with_empty_query_permissions(operation):
    service = make_service(
        identity=SimpleNamespace(domain="member", account_id="reader"),
        permissions={SEND} if operation == "send" else (),
        query_permissions=(),
    )
    await assert_denied(service, operation, AUDIENCE)


@pytest.mark.parametrize(
    "domain,access_domain,send_domain",
    [("admin", None, "member"), ("member", "member", None)],
)
async def test_send_policy_domain_must_match_audience_access_domain(
    domain, access_domain, send_domain
):
    service = make_service(
        identity=SimpleNamespace(domain=domain, account_id="sender"),
        permissions={SEND},
        access_domain=access_domain,
        send_domain=send_domain,
    )
    await assert_denied(service, "send", AUDIENCE)


@pytest.mark.parametrize("operation", ["online", "send"])
async def test_anonymous_identity_cannot_query_or_send(operation):
    await assert_denied(make_service(), operation, AUDIENCE)


@pytest.mark.parametrize("operation", ["online", "send"])
@pytest.mark.parametrize(
    "capability,capabilities,target,global_targets,domain,allowed",
    [
        (None, {CAPABILITY}, MEMBER, False, "admin", False),
        (CAPABILITY, set(), MEMBER, False, "admin", False),
        (CAPABILITY, {CAPABILITY}, MEMBER, False, "admin", True),
        (CAPABILITY, {CAPABILITY}, CLIENT, False, "admin", True),
        (CAPABILITY, set(), AUDIENCE, True, "admin", False),
        (CAPABILITY, {CAPABILITY}, AUDIENCE, False, "admin", False),
        (CAPABILITY, {CAPABILITY}, AUDIENCE, True, "member", False),
        (CAPABILITY, {CAPABILITY}, AUDIENCE, True, "admin", True),
    ],
)
async def test_workload_checks_capability_and_audience_access(
    operation, capability, capabilities, target, global_targets, domain, allowed
):
    service = make_service(
        workload=SimpleNamespace(domain=domain, capabilities=capabilities),
        capability=capability,
        global_targets=global_targets,
    )
    if allowed:
        await invoke(service, operation, target)
        if operation == "online":
            service.runtime.online.query.assert_awaited_once_with(target)
        else:
            service.runtime.receive_delivery.assert_called_once()
            assert service.runtime.receive_delivery.call_args.args[0].message.sender_id is None
    else:
        await assert_denied(service, operation, target)
    service.runtime.security.allowed_policies.assert_not_awaited()


@pytest.mark.parametrize("operation", ["online", "send"])
@pytest.mark.parametrize("target", [AUDIENCE, MEMBER, CLIENT])
@pytest.mark.parametrize("use_redis", [False, True])
async def test_cross_domain_workload_rejected_for_all_target_kinds_local_and_redis(
    operation, target, use_redis
):
    service = make_service(
        workload=SimpleNamespace(domain="member", capabilities={CAPABILITY}),
        capability=CAPABILITY,
        global_targets=True,
        access_domain=None,
    )
    if use_redis:
        service.runtime.transport = SimpleNamespace(publish=AsyncMock(return_value=1))
    else:
        service.runtime.online = None
    with pytest.raises(WebSocketException) as caught:
        await invoke(service, operation, target)
    assert caught.value.error_code is WebSocketErrorCodes.POLICY
    if use_redis:
        service.runtime.online.query.assert_not_awaited()
        service.runtime.transport.publish.assert_not_awaited()
    service.runtime.registry.event_payload.assert_not_called()
    service.runtime.receive_delivery.assert_not_called()


@pytest.mark.parametrize("operation", ["online", "send"])
@pytest.mark.parametrize("target", [AUDIENCE, MEMBER, CLIENT])
@pytest.mark.parametrize("use_redis", [False, True])
async def test_cross_domain_identity_rejected_for_all_target_kinds(operation, target, use_redis):
    service = make_service(
        identity=SimpleNamespace(domain="member", account_id="reader"),
        permissions={SEND} if operation == "send" else {QUERY},
        query_permissions=(),
        access_domain="admin",
        send_domain="member" if operation == "send" else "admin",
    )
    if use_redis:
        service.runtime.transport = SimpleNamespace(publish=AsyncMock(return_value=1))
    else:
        service.runtime.online = None
    with pytest.raises(WebSocketException) as caught:
        await invoke(service, operation, target)
    assert caught.value.error_code is WebSocketErrorCodes.POLICY
    if use_redis:
        service.runtime.online.query.assert_not_awaited()
        service.runtime.transport.publish.assert_not_awaited()
    service.runtime.registry.event_payload.assert_not_called()
    service.runtime.receive_delivery.assert_not_called()


@pytest.mark.parametrize(
    "event",
    [
        {"type": "websocket.disconnect"},
        {"type": "websocket.disconnect", "code": None},
    ],
)
async def test_disconnect_without_close_code_is_marked_not_provided_instead_of_normal(event):
    import asyncio

    from starlette.websockets import WebSocketState

    from framework.starter_websocket.core.socket_connection import SocketConnection
    from framework.starter_websocket.definitions.constants.websocket_constants import (
        WebSocketConstants,
    )

    connection = SocketConnection.__new__(SocketConnection)
    connection.phase = "active"
    connection.websocket = SimpleNamespace(
        receive=AsyncMock(return_value=event),
        client_state=WebSocketState.CONNECTED,
        application_state=WebSocketState.CONNECTED,
        close=AsyncMock(),
    )
    connection.request_close = Mock()
    await connection._read()
    connection.request_close.assert_called_once_with(WebSocketConstants.CLOSE_CODE_NOT_PROVIDED)
    assert WebSocketConstants.CLOSE_CODE_NOT_PROVIDED == 1005

    connection.reader, connection.sender, connection.processors = None, None, []
    connection.close_code = WebSocketConstants.CLOSE_CODE_NOT_PROVIDED
    connection.inbound, connection.outbound, connection.closed = (
        asyncio.Queue(),
        asyncio.Queue(),
        asyncio.Event(),
    )
    connection.runtime = SimpleNamespace(
        settings=SimpleNamespace(send_timeout_seconds=0.05),
        remove=AsyncMock(),
        record_error=Mock(),
    )
    await connection._close()
    connection.websocket.close.assert_not_awaited()


@pytest.mark.parametrize("close_code,expected_phase", [(1001, "shutdown"), (1013, "send")])
async def test_drain_timeouts_record_phase_and_undelivered_counts_before_cleanup(
    close_code, expected_phase
):
    import asyncio
    from collections import deque

    from starlette.websockets import WebSocketState

    from framework.starter_websocket.core.socket_connection import SocketConnection
    from framework.starter_websocket.core.websocket_runtime import WebSocketRuntime

    runtime = WebSocketRuntime.__new__(WebSocketRuntime)
    runtime.settings = SimpleNamespace(shutdown_seconds=0.03, send_timeout_seconds=0.03)
    runtime.errors = deque(maxlen=64)
    runtime.shutdown_drain_timeouts = 0
    runtime.send_drain_timeouts = 0
    runtime.undelivered_messages = 0
    runtime.remove = AsyncMock()

    connection = SocketConnection.__new__(SocketConnection)
    connection.runtime = runtime
    connection.websocket = SimpleNamespace(
        client_state=WebSocketState.CONNECTED,
        application_state=WebSocketState.CONNECTED,
        close=AsyncMock(),
    )
    connection.reader, connection.processors, connection.close_code = None, [], close_code
    connection.inbound, connection.outbound, connection.closed = (
        asyncio.Queue(),
        asyncio.Queue(),
        asyncio.Event(),
    )
    connection.outbound.put_nowait(("msg-1", False))
    connection.outbound.put_nowait(("msg-2", False))
    entered = asyncio.Event()

    async def stuck_sender():
        await connection.outbound.get()
        entered.set()
        try:
            await asyncio.Future()
        finally:
            connection.outbound.task_done()

    connection.sender = asyncio.create_task(stuck_sender())
    try:
        await asyncio.wait_for(entered.wait(), 1)
        await asyncio.wait_for(connection._close(), 1)
        assert connection.closed.is_set()
        assert len(runtime.errors) == 1
        recorded = runtime.errors[0]
        assert isinstance(recorded, TimeoutError)
        assert recorded.phase == expected_phase
        assert recorded.undelivered_outbound >= 2
        if expected_phase == "shutdown":
            assert runtime.shutdown_drain_timeouts == 1
            assert runtime.send_drain_timeouts == 0
        else:
            assert runtime.send_drain_timeouts == 1
            assert runtime.shutdown_drain_timeouts == 0
        assert runtime.undelivered_messages >= 2
        connection.websocket.close.assert_awaited_once_with(close_code)
        runtime.remove.assert_awaited_once_with(connection)
    finally:
        connection.sender.cancel()
        await asyncio.gather(connection.sender, return_exceptions=True)


@pytest.mark.parametrize(
    ("send_policy", "event_policy", "handler_policy"),
    [
        (RoutePolicy(domain="member"), RoutePolicy(domain="admin"), RoutePolicy(domain="admin")),
        (RoutePolicy(domain="admin"), RoutePolicy(domain="member"), RoutePolicy(domain="admin")),
        (RoutePolicy(domain="admin"), RoutePolicy(domain="admin"), RoutePolicy(domain="member")),
        (RoutePolicy.public(), RoutePolicy(domain="admin"), RoutePolicy(domain="admin")),
        (RoutePolicy(domain="admin"), RoutePolicy.public(), RoutePolicy(domain="admin")),
    ],
)
def test_socket_registry_rejects_mismatched_policy_domains_and_public_policies(
    send_policy, event_policy, handler_policy
):
    from pydantic import BaseModel

    from framework.starter_websocket.core.socket_registry import SocketRegistry
    from framework.starter_websocket.model.event_definition import EventDefinition
    from framework.starter_websocket.model.handler_definition import HandlerDefinition

    class _Payload(BaseModel):
        text: str

    class _Audience:
        __socket_audience__ = AudienceDefinition(
            key="infra",
            policy=RoutePolicy(domain="admin"),
            send_policy=send_policy,
            workload_capability=None,
            allow_global_targets=False,
        )

    class _Event:
        __socket_event__ = EventDefinition(
            audience="infra",
            type="notice",
            payload=_Payload,
            policy=event_policy,
            projector=None,
        )

    class _Handler:
        __socket_handler__ = HandlerDefinition(
            audience="infra",
            type="notice",
            payload=_Payload,
            policy=handler_policy,
        )

    security = SimpleNamespace(validate_policy=lambda policy: None)
    with pytest.raises(WebSocketException) as caught:
        SocketRegistry([_Audience, _Event, _Handler], security, default_domain="admin")
    assert caught.value.error_code is WebSocketErrorCodes.CONFIGURATION


async def test_websocket_starter_rejects_unregistered_redis_cache_key():
    from fixtures.cache_fixtures import cache_settings
    from fixtures.config_factory import ConfigFactory
    from framework.starter_cache.core.cache_handler import CacheHandler
    from framework.starter_cache.core.cache_key_registry import CacheKeyRegistry
    from framework.starter_di.definitions.enums.binding_outcome_enum import BindingOutcomeEnum
    from framework.starter_security.config.security_settings import SecuritySettings
    from framework.starter_websocket.config.websocket_settings import WebSocketSettings
    from framework.starter_websocket.spi.websocket_ticket_provider import WebSocketTicketProvider
    from framework.starter_websocket.starter.websocket_starter import WebSocketStarter

    class _Audience:
        __socket_audience__ = AudienceDefinition(
            key="infra",
            policy=RoutePolicy(domain="admin"),
            send_policy=RoutePolicy(domain="admin"),
            workload_capability=None,
            allow_global_targets=False,
        )

    ws_values = {
        **ConfigFactory.values()["config"]["models"]["websocket"],
        "enabled": True,
        "transport": "redis",
        "allowed_origins": ["https://test.example"],
        "signing_secret": "test-only-signing-secret-0123456789",
    }
    ws_settings = WebSocketSettings.model_validate(ws_values)
    cache_keys = CacheKeyRegistry()
    cache_keys.register([], cache_settings())
    values = {
        WebSocketTicketProvider: object(),
        SecuritySettings: SimpleNamespace(default_domain="admin"),
        CacheHandler: object(),
        CacheKeyRegistry: cache_keys,
    }
    container = SimpleNamespace(
        get_binding_diagnostics=lambda: [
            SimpleNamespace(
                component=f"{_Audience.__module__}.{_Audience.__qualname__}",
                outcome=BindingOutcomeEnum.SELECTED,
            )
        ],
        get=lambda key: values[key],
        get_optional=lambda key: values.get(key),
    )
    starter = WebSocketStarter(
        ws_settings, SimpleNamespace(container=container), WebSocketService()
    )
    with pytest.raises(WebSocketException) as caught:
        await starter.open(
            components=[_Audience],
            security=SimpleNamespace(validate_policy=lambda policy: None),
            cache_available=object(),
            routes=object(),
            translator=object(),
            proxies=(),
            logging_owner="owner",
            workers=1,
            reload=False,
        )
    assert caught.value.error_code is WebSocketErrorCodes.CONFIGURATION


async def test_websocket_starter_rejects_missing_cache_key_registry_for_redis_transport():
    from fixtures.config_factory import ConfigFactory
    from framework.starter_cache.core.cache_handler import CacheHandler
    from framework.starter_di.definitions.enums.binding_outcome_enum import BindingOutcomeEnum
    from framework.starter_security.config.security_settings import SecuritySettings
    from framework.starter_websocket.config.websocket_settings import WebSocketSettings
    from framework.starter_websocket.spi.websocket_ticket_provider import WebSocketTicketProvider
    from framework.starter_websocket.starter.websocket_starter import WebSocketStarter

    class _Audience:
        __socket_audience__ = AudienceDefinition(
            key="infra",
            policy=RoutePolicy(domain="admin"),
            send_policy=RoutePolicy(domain="admin"),
            workload_capability=None,
            allow_global_targets=False,
        )

    ws_values = {
        **ConfigFactory.values()["config"]["models"]["websocket"],
        "enabled": True,
        "transport": "redis",
        "allowed_origins": ["https://test.example"],
        "signing_secret": "test-only-signing-secret-0123456789",
    }
    ws_settings = WebSocketSettings.model_validate(ws_values)
    values = {
        WebSocketTicketProvider: object(),
        SecuritySettings: SimpleNamespace(default_domain="admin"),
        CacheHandler: object(),
    }
    container = SimpleNamespace(
        get_binding_diagnostics=lambda: [
            SimpleNamespace(
                component=f"{_Audience.__module__}.{_Audience.__qualname__}",
                outcome=BindingOutcomeEnum.SELECTED,
            )
        ],
        get=lambda key: values[key],
        get_optional=lambda key: values.get(key),
    )
    starter = WebSocketStarter(
        ws_settings, SimpleNamespace(container=container), WebSocketService()
    )
    with pytest.raises(WebSocketException) as caught:
        await starter.open(
            components=[_Audience],
            security=SimpleNamespace(validate_policy=lambda policy: None),
            cache_available=object(),
            routes=object(),
            translator=object(),
            proxies=(),
            logging_owner="owner",
            workers=1,
            reload=False,
        )
    assert caught.value.error_code is WebSocketErrorCodes.CONFIGURATION
