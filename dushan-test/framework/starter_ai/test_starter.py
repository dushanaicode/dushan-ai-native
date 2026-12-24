import base64
import json
import sys
from pathlib import Path
from typing import override

import httpx
import pytest
from pydantic import ValidationError

from fixtures.config_factory import ConfigFactory
from framework.common.dates.date_utils import DateUtils
from framework.common.exception.core.error_code import ErrorCode
from framework.starter_ai import public
from framework.starter_ai.core.ai_handler_registrar import AiHandlerRegistrar
from framework.starter_ai.core.middleware.context_limit_middleware import ContextLimitMiddleware
from framework.starter_ai.core.model_client import ModelClient
from framework.starter_ai.provider.chat_completions_provider import ChatCompletionsProvider
from framework.starter_ai.public import (
    AiApprovalProvider,
    AiErrorCodes,
    AiException,
    AiMiddleware,
    AiModelSource,
    AiSettings,
    AiStarter,
    AiToolSource,
    AiUsageHook,
    BaseProvider,
    FinishChunk,
    ModelRequest,
    ModelTarget,
    Step,
    TextChunk,
    ToolCallingEngine,
    ai_middleware,
    ai_provider,
    provider_for,
)
from framework.starter_config.provider.bootstrap_config_error import BootstrapConfigError
from framework.starter_config.provider.bootstrap_config_provider import BootstrapConfigProvider
from framework.starter_config.provider.config_provider import ConfigProvider
from framework.starter_di.config.di_settings import DiSettings
from framework.starter_di.core.di_container import DiContainer
from framework.starter_di.exception.di_exception import DiException
from framework.starter_i18n.public import I18nTranslator
from framework.starter_scanner.config.scanner_config import ScannerConfig
from framework.starter_scanner.core.component_collector import ComponentCollector
from framework.starter_scanner.core.scan_root import ScanRoot
from framework.starter_scanner.core.scanner_engine import ScannerEngine


@ai_provider("example_chat")
class ExampleChatProvider(ChatCompletionsProvider):
    @override
    def build_request(self, target: ModelTarget, request: ModelRequest) -> httpx.Request:
        outbound = super().build_request(target, request)
        outbound.headers["X-API-Version"] = "1"
        return outbound


@ai_middleware(order=40)
class TextOnlyMiddleware(AiMiddleware):
    @override
    async def before_model(self, step: Step) -> None:
        if step.tool_count:
            raise AiException(AiErrorCodes.PROTOCOL_UNAVAILABLE)


ROOT = Path(public.__file__).parent
KEY = base64.b64encode(bytes(range(32))).decode()
ENV = {"NATIVE_AI_MASTER_KEYS": json.dumps({"one": KEY}), "NATIVE_AI_ACTIVE_KID": "one"}


@pytest.fixture
def components():
    config = ConfigFactory.build(ScannerConfig, "scanner")
    scan = ScannerEngine(config).scan(
        (
            ScanRoot("framework", "framework.starter_ai.provider", ROOT / "provider"),
            ScanRoot("framework", "framework.starter_ai.core.middleware", ROOT / "core/middleware"),
        )
    )
    found = scan.get_components()
    assert {ChatCompletionsProvider, ContextLimitMiddleware} <= set(found)
    return (AiStarter, ModelClient, AiHandlerRegistrar, *found)


@pytest.fixture
def container_factory(components, config_dir, spi, date_utils, translator):
    providers = []

    def create(extra=(), *, enabled=True, bind=True):
        config = {
            "enabled": enabled,
            "private_origins": ["http://inference.test:45340"],
            "master_keys": None,
            "active_kid": None,
        }
        base = config_dir({"config": {"models": {"ai": config}}})
        bootstrap = BootstrapConfigProvider.load(base, environ=ENV if enabled else {})
        configuration = ConfigProvider(bootstrap, [AiSettings])
        providers.append(configuration)
        instances = (
            {key: spi for key in (AiModelSource, AiToolSource, AiApprovalProvider, AiUsageHook)}
            if bind
            else {}
        )
        return DiContainer(
            (*components, *extra),
            configuration=configuration,
            settings=ConfigFactory.build(DiSettings, "di"),
            enabled_modules=frozenset({"framework"}),
            instances={DateUtils: date_utils, I18nTranslator: translator, **instances},
        )

    yield create
    for p in providers:
        p.close()


async def test_scan_extension_real_di_and_reopen(container_factory, server, spi):
    collector = ComponentCollector(ConfigFactory.build(ScannerConfig, "scanner"))
    definitions = collector.collect(sys.modules[__name__], "framework", Path(__file__))
    extension = tuple(item.component for item in definitions)
    assert set(extension) == {ExampleChatProvider, TextOnlyMiddleware}
    container = container_factory(extension)
    await container.startup()
    try:
        starter = container.get(AiStarter)
        runtime = await starter.open()
        assert runtime.is_ready
        assert runtime.protocols["chat_completions"] == "OpenAI Chat Completions"
        assert "example_chat" in runtime.protocols
        assert (
            await runtime.validate_base_url("http://inference.test:45340/v1/")
            == spi.target.base_url
        )
        table = container.get(AiHandlerRegistrar).providers
        assert provider_for("example_chat", table) is container.get(ExampleChatProvider)
        assert len(container.get(list[BaseProvider])) == 2
        with pytest.raises(TypeError):
            table["other"] = container.get(ExampleChatProvider)
        with pytest.raises(AiException):
            provider_for("EXAMPLE_CHAT", table)

        spi.target = spi.target.model_copy(update={"protocol": "example_chat"})
        events = [e async for e in runtime.engine.stream(spi.turn)]
        assert events[-1].data.code == AiErrorCodes.PROTOCOL_UNAVAILABLE.code
        assert not server.requests and not spi.started_steps
        spi.limits = spi.limits.model_copy(update={"max_steps": 1})
        server.enqueue(server.answer())
        events = [e async for e in runtime.engine.stream(spi.turn)]
        assert events[-1].type == "done"
        assert server.headers[0]["x-api-version"] == "1"
        assert server.requests[0]["tool_choice"] == "none"
        assert "tools" not in server.requests[0]
        await starter.close()
        assert not runtime.is_ready
        with pytest.raises(AiException):
            _ = runtime.engine
        assert (await starter.open()).is_ready and not runtime.is_ready
    finally:
        await container.get(AiStarter).close()
        await container.shutdown()


@pytest.mark.parametrize("kind", ["protocol", "order"])
async def test_conflicting_registration_fails_during_startup(kind, container_factory):
    @ai_provider("chat_completions")
    class DuplicateProvider(ChatCompletionsProvider):
        pass

    @ai_middleware(order=10)
    class DuplicateMiddleware(TextOnlyMiddleware):
        pass

    container = container_factory(
        (DuplicateProvider if kind == "protocol" else DuplicateMiddleware,)
    )
    with pytest.raises(DiException) as failure:
        await container.startup()
    assert isinstance(failure.value.__cause__, AiException)
    assert failure.value.__cause__.error_code == AiErrorCodes.REGISTRATION_CONFLICT


def test_invalid_and_double_decorators():
    with pytest.raises(AiException):
        ai_provider("again")(ExampleChatProvider)
    with pytest.raises(AiException):
        ai_middleware(order=20)(TextOnlyMiddleware)
    with pytest.raises(AiException):

        @ai_provider(" ")
        class EmptyCode(ChatCompletionsProvider):
            pass

    with pytest.raises(AiException):
        AiHandlerRegistrar([], [])


@pytest.mark.parametrize("enabled", [False, True])
async def test_disabled_or_missing_spi_never_opens_resources(container_factory, enabled):
    container = container_factory(enabled=enabled, bind=False)
    await container.startup()
    try:
        starter = container.get(AiStarter)
        with pytest.raises(DiException if enabled else AiException):
            await starter.open()
        await starter.close()
        assert container.get(ModelClient)._ssl is None
    finally:
        await container.shutdown()


def test_ai_environment_prefix_ignores_external_variables_and_rejects_unknown_fields(config_dir):
    root = config_dir()
    bootstrap = BootstrapConfigProvider.load(root, environ={"AI_AGENT": "x"})
    assert not ConfigProvider.resolve_model(bootstrap, AiSettings).enabled

    bootstrap = BootstrapConfigProvider.load(root, environ={"NATIVE_AI_AGENT": "x"})
    with pytest.raises(BootstrapConfigError, match="NATIVE_AI_AGENT"):
        ConfigProvider.resolve_model(bootstrap, AiSettings)


def test_only_environment_can_supply_master_keys(config_dir):
    config = {
        "enabled": True,
        "private_origins": [],
        "master_keys": {"one": KEY},
        "active_kid": "one",
    }
    root = config_dir({"config": {"models": {"ai": config}}})
    for environ in (
        {},
        {"NATIVE_AI_ACTIVE_KID": "one"},
        {"NATIVE_AI_MASTER_KEYS": ENV["NATIVE_AI_MASTER_KEYS"]},
        {**ENV, "NATIVE_AI_MASTER_KEYS": '{"one":"a","one":"b"}'},
    ):
        with pytest.raises(BootstrapConfigError) as exc:
            ConfigProvider.resolve_model(
                BootstrapConfigProvider.load(root, environ=environ), AiSettings
            )
        assert KEY not in str(exc.value)
    loaded = ConfigProvider.resolve_model(
        BootstrapConfigProvider.load(root, environ=ENV), AiSettings
    )
    assert loaded.active_kid == "one" and "master_keys" not in loaded.model_dump()
    assert KEY not in repr(loaded)


@pytest.mark.parametrize(
    "keys,active",
    [
        (None, None),
        ({}, None),
        ({"one": KEY}, "other"),
        ({"one": KEY, "two": KEY}, "one"),
        ({"invalid.key": KEY}, "invalid.key"),
        ({"x": KEY + "!"}, "x"),
        ({"x": "bad"}, "x"),
        ({"x": "YWJj"}, "x"),
    ],
)
def test_invalid_key_ring(keys, active):
    with pytest.raises(ValidationError) as exc:
        AiSettings(enabled=True, master_keys=keys, active_kid=active, private_origins=[])
    assert KEY not in str(exc.value)


@pytest.mark.parametrize(
    "origins",
    [
        ["https://a.test:443", "HTTPS://A.test"],
        ["*"],
        ["http://host.test/"],
        ["http://user@host.test"],
        ["http://host.test/v1"],
        ["http://host.test?"],
    ],
)
def test_private_origins_must_be_unique_exact_origins(origins):
    with pytest.raises(ValidationError):
        AiSettings(enabled=False, master_keys=None, active_kid=None, private_origins=origins)


def test_translations_cover_all_codes():
    codes = [v for v in AiErrorCodes.__dict__.values() if isinstance(v, ErrorCode)]
    assert sorted(c.code for c in codes) == list(range(1022000, 1022020))
    for lang in ("zh-CN", "en-US"):
        messages = json.loads((ROOT / f"definitions/i18n/{lang}.json").read_text(encoding="utf-8"))
        assert set(messages) == {c.message_key for c in codes}
        for code in codes:
            assert messages[code.message_key].strip()
            if lang == "zh-CN":
                assert messages[code.message_key] == code.description


async def test_new_stream_protocol_and_middleware_order(client, spi, date_utils, translator):
    trace = []

    @ai_provider("plain")
    class PlainProvider(BaseProvider):
        @override
        async def stream(self, target, request):
            trace.append("model")
            yield TextChunk(kind="text", text="一次")
            yield FinishChunk(kind="finish", reason="stop")

    @ai_middleware(order=5)
    class EarlyMiddleware(AiMiddleware):
        @override
        async def before_model(self, step):
            trace.append(("early", step.index))

    @ai_middleware(order=30)
    class LateMiddleware(AiMiddleware):
        @override
        async def before_model(self, step):
            trace.append(("late", step.index))

    handlers = AiHandlerRegistrar(
        [ChatCompletionsProvider(client), PlainProvider()],
        [LateMiddleware(), EarlyMiddleware(), ContextLimitMiddleware()],
    )
    spi.target = spi.target.model_copy(update={"protocol": "plain"})
    engine = ToolCallingEngine(handlers, spi, spi, spi, spi, date_utils, translator)
    events = [e async for e in engine.stream(spi.turn)]
    assert [ev.type for ev in events] == ["start", "delta", "usage", "done"]
    assert trace == [("early", 1), ("late", 1), "model"]


def test_upstream_failed_guides_address_check():
    expected = "暂时连不上模型服务，请稍后再试；一直出现时，请管理员检查接口地址"
    assert AiErrorCodes.UPSTREAM_FAILED.description == expected
    key = AiErrorCodes.UPSTREAM_FAILED.message_key
    assert (
        json.loads((ROOT / "definitions/i18n/zh-CN.json").read_text(encoding="utf-8"))[key]
        == expected
    )
    text = json.loads((ROOT / "definitions/i18n/en-US.json").read_text(encoding="utf-8"))[key]
    assert "address" in text.lower() and "administrator" in text.lower()
