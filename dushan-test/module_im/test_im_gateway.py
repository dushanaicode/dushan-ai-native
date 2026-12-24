import hashlib
import hmac
import time
from dataclasses import replace
from datetime import UTC, datetime, timedelta
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import AsyncMock, Mock

import pytest
import yaml
from fastapi import HTTPException
from pydantic import ValidationError
from redis.exceptions import RedisError
from starlette.requests import Request
from starlette.responses import Response

from fixtures.config_factory import ConfigFactory
from framework.common.utils import JsonUtils
from framework.starter_config.provider.bootstrap_config_error import BootstrapConfigError
from framework.starter_config.provider.bootstrap_config_provider import BootstrapConfigProvider
from framework.starter_config.public import ConfigProvider
from framework.starter_security.public import (
    LoginSession,
    SecurityErrorCodes,
    SecurityException,
    SecurityRealm,
)
from framework.starter_websocket.public import SocketMessage, WebSocketException
from module_im.config.im_settings import ImSettings
from module_im.controller.internal.consume_request import ConsumeRequest
from module_im.controller.internal.im_gateway_controller import CHECK_REQUEST, ImGatewayController
from module_im.framework.websocket.im_gateway_publisher import ImGatewayPublisher
from module_im.framework.websocket.im_service_socket import MEMBER_AUDIENCE, SERVICE_AUDIENCE
from module_im.framework.websocket.im_socket_audience import IM_AUDIENCE
from module_im.service.desk.notify import ServiceNotifier
from module_im.service.realtime.im_gateway_service import ImGatewayService
from module_im.spi.im_revocation import ImRevocation
from server.starter_server import StarterServer

pytestmark = pytest.mark.unit

ORIGIN = "https://app.example.test"
GATEWAY = {"ws_mode": "gateway", "gateway_token": "t" * 32, "signing_secret": "k" * 32}


def test_mode_is_required_static_and_unambiguous(tmp_path):
    data = ConfigFactory.values()
    config = tmp_path / "application.yaml"
    config.write_text(yaml.safe_dump(data), encoding="utf8")

    def resolve(environ):
        provider = BootstrapConfigProvider.load(tmp_path, app_env="test", environ=environ)
        return ConfigProvider.resolve_model(provider, ImSettings)

    for value in (None, "", "Direct", "auto", "direct,gateway", '["direct","gateway"]'):
        with pytest.raises(BootstrapConfigError, match="config.models.im.ws_mode"):
            resolve({} if value is None else {"NATIVE_IM_WS_MODE": value})
    assert resolve({"NATIVE_IM_WS_MODE": "direct"}).ws_mode == "direct"
    gateway = {f"NATIVE_IM_{k.upper()}": v for k, v in GATEWAY.items()}
    assert resolve(gateway).ws_mode == "gateway"
    for field in ("gateway_token", "signing_secret"):
        incomplete = gateway.copy()
        del incomplete[f"NATIVE_IM_{field.upper()}"]
        with pytest.raises(BootstrapConfigError, match=rf"config\.models\.im\.{field}"):
            resolve(incomplete)
    with pytest.raises(ValueError, match="modules.enabled"):
        StarterServer.create_app(
            base_dir=tmp_path, app_env="test", environ={"NATIVE_IM_WS_MODE": "gateway"}
        )
    data["modules"]["enabled"] = ["framework", "system", "im"]
    data["config"]["models"]["im"]["ws_mode"] = "direct"
    config.write_text(yaml.safe_dump(data), encoding="utf8")
    assert resolve({}).ws_mode == "direct"
    with pytest.raises(ValueError, match="NATIVE_IM_WS_MODE"):
        StarterServer.create_app(
            base_dir=tmp_path, app_env="test", environ={"NATIVE_IM_WS_MODE": "gateway"}
        )


@pytest.mark.parametrize(
    "override",
    [
        {"signing_secret": None},
        {"signing_secret": "k" * 31},
        {"gateway_token": None},
        {"gateway_token": "t" * 31},
        {"gateway_token": "t" * 32 + "\n"},
        {"signing_secret": "t" * 32},
    ],
)
def test_gateway_requires_separate_secrets(override):
    with pytest.raises(ValidationError):
        ImSettings.model_validate(GATEWAY | override)


def test_im_forbids_disabled_ws_and_shared_channel_secret():
    publisher = ImGatewayPublisher()
    publisher.settings = ImSettings.model_validate(GATEWAY)
    publisher.websocket = SimpleNamespace(
        enabled=False, signing_secret=publisher.settings.signing_secret, cache_client="default"
    )
    publisher.redis = SimpleNamespace(password=None, clients=[SimpleNamespace(name="default")])
    publisher.mq = SimpleNamespace(signing_secret=None)
    with pytest.raises(ValueError, match="websocket.enabled"):
        publisher.validate()
    publisher.websocket.enabled = True
    with pytest.raises(ValueError, match="websocket.signing_secret"):
        publisher.validate()
    publisher.websocket.signing_secret = None
    publisher.mq.signing_secret = publisher.settings.signing_secret
    with pytest.raises(ValueError, match="mq.signing_secret"):
        publisher.validate()
    publisher.mq.signing_secret = None
    publisher.websocket.namespace = "other"
    with pytest.raises(ValueError, match="websocket.namespace"):
        publisher.validate()
    publisher.websocket.namespace = "dushan-ai-native"
    publisher.security = SimpleNamespace(application_id="other")
    with pytest.raises(ValueError, match="security.application_id"):
        publisher.validate()
    publisher.security.application_id = "dushan-ai-native"
    publisher.validate()


def make_controller():
    controller = ImGatewayController()
    controller.settings = ImSettings.model_validate(GATEWAY)
    controller.gateway = AsyncMock()
    return controller


def request(data, *, tokens=("t" * 32,), host="127.0.0.1", extra=()):
    headers = [(b"x-im-gateway-token", token.encode()) for token in tokens]
    scope = {
        "type": "http",
        "client": (host, 1234),
        "headers": [*headers, (b"content-type", b"application/json"), *extra],
        "query_string": b"",
    }
    return Request(scope, receive=AsyncMock(return_value={"type": "http.request", "body": data}))


@pytest.mark.parametrize(
    "kwargs",
    [
        {"tokens": ()},
        {"tokens": ("wrong",)},
        {"tokens": ("t" * 32,) * 2},
        {"host": "8.8.8.8"},
        {"host": "203.0.113.7"},
        {"extra": [(b"authorization", b"Bearer user")]},
        {"extra": [(b"x-forwarded-for", b"127.0.0.1")]},
    ],
)
async def test_service_credentials_checked_before_decode(kwargs):
    ctl = make_controller()
    for endpoint in (ctl.consume, ctl.check):
        with pytest.raises(SecurityException) as error:
            await endpoint(request(b"bad", **kwargs), Response())
        assert error.value.error_code is SecurityErrorCodes.DENIED
    ctl.gateway.consume.assert_not_awaited()
    ctl.gateway.check.assert_not_awaited()


@pytest.mark.parametrize(
    "body",
    [
        b'{"v":1,"op":"ready","v":1}',
        b'{"v":true,"op":"ready"}',
        b'{"v":2,"op":"ready"}',
        b'{"v":1,"op":"ready","accountId":"1"}',
        b'{"v":1,"op":"unknown"}',
        b'{"v":1,"op":"delivery"}',
    ],
)
async def test_invalid_checks_never_get_an_identity(body):
    ctl = make_controller()
    with pytest.raises(HTTPException):
        await ctl.check(request(body), Response())
    ctl.gateway.check.assert_not_awaited()


@pytest.mark.parametrize(
    "fields",
    [
        {"domain": "member"},
        {"audience": "system"},
        {"app": "test"},
        {"accountId": "11"},
        {"ticket": "a" * 15},
        {"ticket": "b" * 513},
        {"ticket": "+" * 32},
    ],
)
def test_consume_does_not_accept_identity_or_invalid_ticket(fields):
    with pytest.raises(ValidationError):
        ConsumeRequest.model_validate(
            {"v": 1, "ticket": "a" * 64, "audience": "im", "origin": ORIGIN} | fields
        )


def make_gateway():
    identity = LoginSession(
        application_id="test",
        domain="admin",
        account_id="12",
        realm=SecurityRealm.ACCOUNT,
        token_digest="1" * 64,
        session_id="31",
        family_id="family-a",
        expires_at=datetime.now(UTC) + timedelta(minutes=10),
        revoked=False,
        account_enabled=True,
        credential_revision=1,
        current_credential_revision=1,
        authorization_revision="2:3",
        scopes=frozenset({"chat", "users"}),
        dept_id="23",
    )
    service = ImGatewayService()
    runtime = SimpleNamespace(
        is_ready=True,
        settings=SimpleNamespace(allowed_origins=(ORIGIN,)),
        registry=SimpleNamespace(
            audience=Mock(return_value=replace(IM_AUDIENCE, external=True)), event=Mock()
        ),
    )
    service.websocket = SimpleNamespace(require_runtime=lambda: runtime)
    service.tickets = SimpleNamespace(consume=AsyncMock(return_value=identity))
    service.tokens = SimpleNamespace(resolve=AsyncMock(return_value=identity))
    client = AsyncMock()
    client.set.return_value = True
    client.pexpireat.return_value = True
    service.cache = SimpleNamespace(
        get_client=lambda key: client, build_full_key=lambda key, digest: "im:" + digest
    )

    async def run(resolve, policy, callback):
        assert policy == IM_AUDIENCE.policy
        return await callback(await resolve(application_id="test", domain=policy.domain))

    service.security = SimpleNamespace(
        run_authenticated=run, settings=SimpleNamespace(application_id="test")
    )
    service.publisher = ImGatewayPublisher()
    service.publisher.security = service.security.settings
    service.projection = SimpleNamespace(sender_for_recipient=AsyncMock(return_value="11"))
    return service, client, identity


async def test_reference_lifetime_projection_revocation_and_permission_version():
    gateway, client, session = make_gateway()
    body = ConsumeRequest(v=1, ticket="a" * 64, origin=ORIGIN, audience="im")
    with pytest.raises(WebSocketException):
        await gateway.consume(body.model_copy(update={"origin": ORIGIN + "/"}))
    gateway.tickets.consume.assert_not_awaited()
    data = await gateway.consume(body)
    gateway.tickets.consume.assert_awaited_once_with(
        body.ticket, application_id="test", domain="admin", audience="im"
    )
    assert set(data) == {
        "v",
        "clientId",
        "ref",
        "app",
        "accountId",
        "domain",
        "audience",
        "familyTag",
        "expiresAtMs",
    }
    key, raw = client.set.await_args.args
    assert key == "im:" + hashlib.sha256(data["ref"].encode()).hexdigest()
    assert session.family_id.encode() not in raw and data["ref"].encode() not in raw
    assert set(JsonUtils.loads(raw)) == (set(data) - {"ref"}) | {"version", "digest"}
    assert 0 < client.set.await_args.kwargs["pxat"] - time.time_ns() // 1_000_000 <= 90000
    assert gateway._deadline(1) == 1
    ref = {k: data[k] for k in ("v", "clientId", "ref", "audience")}

    async def check(op="session", **extra):
        return await gateway.check(CHECK_REQUEST.validate_python({**ref, "op": op, **extra}))

    client.get.return_value = None
    assert await check() == {"decision": "close"}
    client.get.return_value = raw
    assert await check(clientId="f" * 32) == {"decision": "close"}
    gateway.tokens.resolve.assert_not_awaited()
    assert await check("refresh") == {"decision": "drop"}
    delivery = {"op": "delivery", "conversationId": "9223372036854775807", "seq": "2"}
    answer = await check(**delivery)
    assert answer["decision"] == "deliver"
    frame = answer["frame"]
    assert set(frame) == {"type", "senderId", "payload", "timestamp"}
    assert frame["type"] == "im-message" and frame["senderId"] == "11"
    assert frame["payload"] == {"conversationId": delivery["conversationId"], "seq": "2"}
    gateway.projection.sender_for_recipient.return_value = None
    assert await check(**delivery) == {"decision": "drop"}
    client.pexpireat.assert_not_awaited()
    assert await check() == {"decision": "keep"}
    client.pexpireat.assert_awaited_once()
    client.pexpireat.return_value = False
    assert await check() == {"decision": "close"}
    for field, value in [
        ("domain", "member"),
        ("account_id", "13"),
        ("token_digest", "2" * 64),
        ("family_id", "new"),
        ("authorization_revision", "2:4"),
        ("credential_revision", 2),
        ("dept_id", "24"),
        ("scopes", frozenset()),
    ]:
        gateway.tokens.resolve.return_value = session.model_copy(update={field: value})
        assert await check(**delivery) == {"decision": "close"}
    assert gateway.projection.sender_for_recipient.await_count == 2
    gateway.tokens.resolve.return_value = None
    assert await check() == {"decision": "close"}
    gateway.tokens.resolve.side_effect = SecurityException(SecurityErrorCodes.UNAVAILABLE)
    with pytest.raises(SecurityException):
        await check()


async def test_publish_failure_logs_only_the_classification(monkeypatch):
    warning = Mock()
    monkeypatch.setattr(
        "module_im.framework.websocket.im_gateway_publisher.logger.warning", warning
    )
    publisher = ImGatewayPublisher()
    publisher.websocket = Mock(namespace="test", command_timeout_seconds=2)
    publisher.settings = ImSettings.model_validate(GATEWAY)
    publisher.security = SimpleNamespace(application_id="test")
    publisher.cache = Mock()
    publisher.cache.get_client.return_value.publish = AsyncMock(
        side_effect=[2, 0, TimeoutError("private"), RedisError("private")]
    )

    async def send():
        return await publisher.publish("invalidate", familyTag="private")

    assert await send() == 2
    warning.assert_not_called()
    assert await send() == 0
    with pytest.raises(TimeoutError):
        await send()
    with pytest.raises(WebSocketException):
        await send()
    assert [call.args for call in warning.call_args_list] == [
        (f"IM_GATEWAY_PUBLISH_FAILED reason={reason}",)
        for reason in ("no_subscriber", "timeout", "redis")
    ]


async def test_invalidate_uses_one_transport_only():
    handler = ImRevocation()
    handler.gateway = ImGatewayPublisher()
    handler.gateway.security = SimpleNamespace(application_id="test")
    handler.gateway.publish = AsyncMock()
    handler.websocket = AsyncMock()
    handler.security = AsyncMock()
    handler.settings = SimpleNamespace(ws_mode="gateway")
    await handler.invalidate("family-a")
    handler.gateway.publish.assert_awaited_once_with(
        "invalidate", familyTag=handler.gateway.family_tag("family-a")
    )
    handler.security.run_workload.assert_not_awaited()
    handler.settings = SimpleNamespace(ws_mode="direct")
    await handler.invalidate("family-a")
    handler.security.run_workload.assert_awaited_once_with(
        "module_im",
        handler.websocket.invalidate,
        capability="websocket:invalidate",
        family_id="family-a",
    )
    assert handler.gateway.publish.await_count == 1


def test_shared_downlink_vectors_use_original_bytes_and_bounded_length(monkeypatch):
    fixture = JsonUtils.loads(Path(__file__).with_name("im_down_v1.json").read_bytes())
    key = bytes(fixture["testKeyBytes"])
    publisher = ImGatewayPublisher()
    publisher.settings = ImSettings.model_validate(GATEWAY | {"signing_secret": key.decode()})
    publisher.security = SimpleNamespace(application_id=fixture["app"])
    for case in fixture["samples"]:
        raw = case["utf8"].encode()
        tag = bytes.fromhex(case["tagHex"])
        assert hmac.compare_digest(hmac.digest(key, raw, "sha256"), tag) == (
            case["name"] != "tampered"
        )
        if case["name"] == "duplicate":
            with pytest.raises(ValueError):
                JsonUtils.loads(raw)
            continue
        parsed = JsonUtils.loads(raw)
        if case["name"].startswith("clock-"):
            assert (abs(fixture["nowMs"] - parsed["issuedAtMs"]) <= 10000) == (
                case["expected"] == "accept"
            )
        if case["expected"] == "accept":
            monkeypatch.setattr(time, "time_ns", lambda: parsed["issuedAtMs"] * 1_000_000)
            if parsed["action"] == "deliver":
                actual = publisher.encode(
                    "deliver",
                    target=parsed["target"],
                    conversationId=parsed["conversationId"],
                    seq=parsed["seq"],
                )
            else:
                actual = publisher.encode("invalidate", familyTag=publisher.family_tag("fixture"))
            assert actual == tag + raw
    with pytest.raises(WebSocketException):
        publisher.encode("invalidate", familyTag="a" * 4096)


@pytest.mark.parametrize("value", [1, "0", "01", "-1", "9223372036854775808"])
def test_delivery_requires_exact_positive_decimal_strings(value):
    with pytest.raises(ValidationError):
        CHECK_REQUEST.validate_python(
            {
                "v": 1,
                "op": "delivery",
                "clientId": "a" * 32,
                "ref": "b" * 64,
                "audience": "im",
                "conversationId": "1",
                "seq": value,
            }
        )


@pytest.mark.parametrize("audience", [SERVICE_AUDIENCE, MEMBER_AUDIENCE])
async def test_gateway_service_projection_rechecks_each_target(audience):
    gateway, client, session = make_gateway()
    runtime = gateway.websocket.require_runtime()
    declarations = {
        definition.key: replace(definition, external=True)
        for definition in (IM_AUDIENCE, SERVICE_AUDIENCE, MEMBER_AUDIENCE)
    }
    runtime.registry.audience.side_effect = declarations.__getitem__
    ready = await gateway.check(CHECK_REQUEST.validate_python({"v": 1, "op": "ready"}))
    assert ready == {"v": 1, "mode": "gateway", "audiences": list(declarations)}
    domain = audience.policy.domain
    identity = session.model_copy(update={"domain": domain})
    gateway.tickets.consume.return_value = identity
    gateway.tokens.resolve.return_value = identity

    async def run(resolve, policy, callback):
        assert policy == audience.policy
        return await callback(await resolve(application_id="test", domain=domain))

    gateway.security.run_authenticated = run
    gateway.service_projection = AsyncMock()
    origin = "http://tauri.localhost" if domain == "member" else ORIGIN
    body = ConsumeRequest(v=1, ticket="a" * 64, origin=origin, audience=audience.key)
    other_origin = ORIGIN if domain == "member" else "tauri://localhost"
    with pytest.raises(WebSocketException):
        await gateway.consume(body.model_copy(update={"origin": other_origin}))
    gateway.tickets.consume.assert_not_awaited()
    binding = await gateway.consume(body)
    client.get.return_value = client.set.await_args.args[1]
    ref = {key: binding[key] for key in ("v", "clientId", "ref", "audience")}
    refresh = CHECK_REQUEST.validate_python({**ref, "op": "refresh"})
    payload = {"conversationId": "22", "seq": "3"}
    delivery = CHECK_REQUEST.validate_python({**ref, "op": "delivery", **payload})
    for request, kind, expected in (
        (refresh, "im-service-refresh", {}),
        (delivery, "im-service-message", payload),
    ):
        answer = await gateway.check(request)
        assert answer["decision"] == "deliver"
        assert set(answer["frame"]) == {"type", "timestamp", "payload"}
        assert answer["frame"]["type"] == kind
        assert answer["frame"]["payload"] == expected
    gateway.service_projection.for_recipient.return_value = None
    assert await gateway.check(delivery) == {"decision": "drop"}
    assert await gateway.check(refresh.model_copy(update={"audience": "im"})) == {
        "decision": "close"
    }
    gateway.projection.sender_for_recipient.assert_not_awaited()
    gateway.service_projection.for_recipient.side_effect = TimeoutError()
    with pytest.raises(TimeoutError):
        await gateway.check(delivery)


async def test_gateway_notifier_never_sends_direct_after_failure():
    notifier = ServiceNotifier()
    notifier.settings = SimpleNamespace(ws_mode="gateway")
    notifier.gateway = AsyncMock()
    notifier.gateway.publish.side_effect = [TimeoutError(), 1]
    notifier.security = AsyncMock()
    await notifier._send("admin", 8, SocketMessage(type="im-service-refresh", payload={}))
    payload = {"conversationId": "23", "seq": "7"}
    await notifier._send("member", 9, SocketMessage(type="im-service-message", payload=payload))
    notifier.security.run_workload.assert_not_awaited()
    before, after = notifier.gateway.publish.await_args_list
    assert before.args == ("refresh",)
    assert before.kwargs == {
        "target": {"domain": "admin", "accountId": "8", "audience": "im-service"}
    }
    assert after.args == ("deliver",)
    assert after.kwargs == {
        "target": {"domain": "member", "accountId": "9", "audience": "im-member"},
        **payload,
    }
