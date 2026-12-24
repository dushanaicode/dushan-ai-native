import json
import secrets
import shutil
from datetime import datetime
from pathlib import Path
from types import SimpleNamespace

import pytest
import yaml
from cryptography.hazmat.primitives import serialization
from cryptography.hazmat.primitives.asymmetric import rsa
from fastapi.routing import APIRoute
from pydantic import ValidationError
from sqlalchemy.ext.asyncio import create_async_engine

from fixtures.config_factory import ConfigFactory
from fixtures.database_fixtures import owned_tables
from framework.common.enums import ApplicationEnvironmentEnum
from framework.common.exception import ConfigurationException
from framework.starter_config.provider.bootstrap_config_error import BootstrapConfigError
from framework.starter_config.provider.bootstrap_config_provider import BootstrapConfigProvider
from framework.starter_config.public import ConfigProvider
from framework.starter_module.config.module_settings import ModuleSettings
from framework.starter_module.core.module_loader import ModuleLoader
from framework.starter_security.public import SecurityRealm
from framework.starter_web.public import AccessLogPolicy, RoutePolicy
from module_pay.channel.contract import PayChannel
from module_pay.config.pay_settings import PaySettings
from module_pay.config.pay_startup import PayStartup
from module_pay.dal.dataobject.pay_app_do import PayAppDO
from module_pay.dal.dataobject.pay_channel_do import PayChannelDO
from module_pay.dal.mapper.pay_app_mapper import PayAppMapper
from module_pay.spi.workload.pay_workload_capabilities import PayWorkloadCapabilities
from module_system.service.workload.system_workload_service import SystemWorkloadService
from server.bootstrap.bootstrap_error import BootstrapError
from server.bootstrap.bootstrap_step_spec import APP_BOOTSTRAP_STEPS
from server.starter_server import StarterServer

pytestmark = pytest.mark.unit
CONTRACTS = Path(__file__).parents[1] / "contracts"


@pytest.fixture
def local():
    return json.loads((CONTRACTS / "local-config.json").read_text("utf-8"))


def test_pay_requires_explicit_enable_and_real_imports():
    settings = ConfigFactory.build(ModuleSettings, "modules")
    assert "module_pay" in settings.packages and "pay" not in settings.enabled
    assert all(module.definition.name != "pay" for module in ModuleLoader.load(settings))
    with pytest.raises(ConfigurationException):
        ModuleLoader.load(settings.model_copy(update={"enabled": ("framework", "pay")}))
    modules = ModuleLoader.load(
        settings.model_copy(update={"enabled": ("framework", "system", "infra", "member", "pay")})
    )
    pay = next(module for module in modules if module.definition.name == "pay")
    assert pay.definition.requires == ("framework", "system", "infra", "member")


def test_environment_and_missing_secrets_are_sanitized(config_dir, local):
    root = config_dir()
    with pytest.raises(BootstrapConfigError):
        ConfigProvider.resolve_model(BootstrapConfigProvider.load(root, environ={}), PaySettings)
    env = {
        "NATIVE_PAY_" + k.upper(): v if isinstance(v, str) else json.dumps(v)
        for k, v in local.items()
    }
    assert ConfigProvider.resolve_model(
        BootstrapConfigProvider.load(root, environ=env), PaySettings
    ) == PaySettings.model_validate(local)
    marker = secrets.token_hex(32)
    env["NATIVE_PAY_CREDENTIALS"] = json.dumps(
        [
            dict(
                mode="dev",
                product="WX_NATIVE",
                merchant_no="123",
                gateway_app_id="wx12",
                credential_ref="WX",
                api_v3_key=marker,
            )
        ]
    )
    with pytest.raises(BootstrapConfigError) as report:
        ConfigProvider.resolve_model(BootstrapConfigProvider.load(root, environ=env), PaySettings)
    assert "private_key" in str(report.value) and marker not in str(report.value)
    assert report.value.__cause__ is None


@pytest.mark.parametrize(
    "changes",
    [
        {"mode": "prod"},
        {"mode": "staging"},
        {"mock_enabled": False},
        {"credentials": []},
        {"max_connections": 0},
        {"read_timeout_seconds": 0},
        {"total_timeout_seconds": 61},
        {"callback_origin": "http://invalid.example"},
        {"callback_origin": "https://user@invalid.example"},
        {"callback_origin": "https://invalid.example/path"},
        {"gateway": "https://invalid.example"},
        {"query_backoff_minutes": [1]},
        {"notice_backoff_minutes": []},
    ],
)
def test_bad_configuration_fails_before_use(local, changes):
    with pytest.raises(ValidationError):
        PaySettings.model_validate({**local, **changes})


def test_reject_environment_mixup_and_duplicate_binding(local):
    mock = local["credentials"][0]
    for item in (
        mock,
        dict(mock, product="UNKNOWN"),
        dict(mock, mode="test"),
        dict(mock, merchant_no="OTHER"),
    ):
        with pytest.raises(ValidationError):
            PaySettings.model_validate(dict(local, credentials=[mock, item]))
    marker = secrets.token_hex(32)
    real = dict(
        mode="prod",
        credential_ref="ALI",
        merchant_no="101",
        gateway_app_id="102",
        product="ALI_PC",
        sandbox=False,
        private_key=marker,
        platform_public_key=secrets.token_hex(33),
    )
    cfg = dict(
        local,
        mode="prod",
        mock_enabled=False,
        callback_origin="https://pay.example",
        credentials=[real],
    )
    for item in (
        dict(real, sandbox=True),
        dict(real, credential_ref="ALI_SANDBOX"),
        dict(real, mode="test"),
        dict(real, private_key=""),
    ):
        with pytest.raises(ValidationError):
            PaySettings.model_validate(dict(cfg, credentials=[item]))
    with pytest.raises(ValidationError):
        PaySettings.model_validate(dict(cfg, callback_origin="https://sandbox.example"))
    settings = PaySettings.model_validate(cfg)
    assert marker not in repr(settings) and marker not in settings.model_dump_json()
    startup = PayStartup()
    startup.settings = settings
    apps = [PayAppDO(id=1, app_code="DEMO", status=0)]
    with pytest.raises(ConfigurationException):
        startup.validate_bindings(
            apps,
            [PayChannelDO(**{k: v for k, v in mock.items() if k != "mode"}, app_id=1, status=0)],
        )
    channel = PayChannelDO(
        app_id=1,
        product="ALI_PC",
        merchant_no="101",
        gateway_app_id="102",
        credential_ref="ALI",
        status=0,
    )
    startup.validate_bindings(apps, [channel])
    with pytest.raises(ConfigurationException):
        startup.validate_bindings(apps, [channel, channel])
    with pytest.raises(ConfigurationException):
        startup.validate_bindings([], [])
    channel.merchant_no = "103"
    with pytest.raises(ConfigurationException):
        startup.validate_bindings(apps, [channel])
    channel.credential_ref = "REMOVED"
    with pytest.raises(ConfigurationException):
        startup.validate_bindings(apps, [channel])
    consumer = SimpleNamespace(app_code="DEMO")
    startup.validate_consumer([consumer])
    for handlers in ([], [consumer, consumer], [SimpleNamespace(app_code="OTHER")]):
        with pytest.raises(ConfigurationException):
            startup.validate_consumer(handlers)


async def test_real_validators_and_key_size(local):
    marker = secrets.token_hex(16)
    item = dict(
        product="WX_NATIVE",
        mode="prod",
        merchant_no="123",
        gateway_app_id="wx1",
        credential_ref="WX",
        certificate_serial="A123",
        merchant_certificate=secrets.token_hex(32),
        private_key=secrets.token_hex(32),
        platform_public_key=secrets.token_hex(32),
        platform_key_id="PUB_KEY_ID_123",
        api_v3_key=marker,
    )
    cfg = dict(
        local,
        mode="prod",
        mock_enabled=False,
        credentials=[item],
        callback_origin="https://pay.example",
    )
    startup = PayStartup()
    startup.settings = PaySettings.model_validate(cfg)
    with pytest.raises(ConfigurationException):
        await startup.validate_material([])
    for invalid in (marker[:-1], marker + "A", "中" * 32):
        with pytest.raises(ValidationError) as error:
            PaySettings.model_validate(dict(cfg, credentials=[dict(item, api_v3_key=invalid)]))
        assert invalid not in str(error.value)
    calls = []

    async def validate(credential):
        calls.append(credential.credential_ref)

    adapter = SimpleNamespace(product="WX_NATIVE", validate_credentials=validate)
    with pytest.raises(ConfigurationException):
        await startup.validate_material([adapter, adapter])
    await startup.validate_material([adapter])
    assert calls == ["WX"]


async def test_environment_from_deployment_wins(local):
    startup = PayStartup()
    startup.settings = PaySettings.model_validate(local)
    startup.environment = ApplicationEnvironmentEnum.PRODUCTION
    with pytest.raises(ConfigurationException, match="pay.mode"):
        await startup.validate()


@pytest.fixture
def production():
    path = Path(__file__).parents[3] / "dushan-backend/application-prod.yaml"
    return yaml.safe_load(path.read_text("utf-8"))


def _alipay_credential():
    merchant = rsa.generate_private_key(65537, 2048)
    platform = rsa.generate_private_key(65537, 2048)
    return dict(
        mode="prod",
        product="ALI_PC",
        credential_ref="ALI",
        merchant_no="2088123456789012",
        gateway_app_id="2026122000000001",
        sandbox=False,
        private_key=merchant.private_bytes(
            serialization.Encoding.PEM,
            serialization.PrivateFormat.PKCS8,
            serialization.NoEncryption(),
        ).decode(),
        platform_public_key=platform.public_key()
        .public_bytes(serialization.Encoding.PEM, serialization.PublicFormat.SubjectPublicKeyInfo)
        .decode(),
    )


def _assert_routes(app, *, enabled, mock):
    expected = {}
    if enabled:
        for domain in ("admin", "member"):
            for row in json.loads((CONTRACTS / f"{domain}.json").read_bytes()):
                if not mock and row["path"].endswith("/mock-pay"):
                    continue
                expected[row["method"], row["path"]] = RoutePolicy(
                    realm=SecurityRealm.ACCOUNT,
                    domain=domain,
                    permissions=tuple(row["permissions"]),
                )
        for path in (
            "wechat/{channelId}/payment",
            "wechat/{channelId}/refund",
            "alipay/{channelId}",
        ):
            expected["POST", f"/admin-api/pay/notify/{path}"] = RoutePolicy.public()
    actual = {}
    for route in app.routes:
        if isinstance(route, APIRoute) and route.path.startswith(
            ("/admin-api/pay/", "/app-api/pay/")
        ):
            if not route.path.startswith("/admin-api/pay/notify/"):
                assert route.summary and " / " not in route.summary
            assert vars(route.endpoint)[AccessLogPolicy.ATTRIBUTE].enabled is False
            for method in route.methods:
                actual[method, route.path] = vars(route.endpoint)[RoutePolicy.ATTRIBUTE]
    assert actual == expected


@pytest.mark.parametrize("contamination", ["mock", "sandbox"])
async def test_production_rejects_test_channels_at_startup(
    config_dir, local, production, contamination
):
    values = ConfigFactory.values()
    values["modules"]["enabled"] = ["framework", "system", "infra", "member", "pay"]
    local["mode"] = "prod"
    if contamination == "mock":
        local["credentials"][0]["mode"] = "prod"
    else:
        local.update(mock_enabled=False, callback_origin="https://pay.example")
        local["credentials"] = [dict(_alipay_credential(), sandbox=True)]
    credentials = local.pop("credentials")
    values["config"]["models"]["pay"] = local
    with pytest.raises(BootstrapError) as error:
        app = StarterServer.create_app(
            base_dir=config_dir(values, prod=production),
            app_env="prod",
            environ={"NATIVE_PAY_CREDENTIALS": json.dumps(credentials)},
        )
        async with app.router.lifespan_context(app):
            pytest.fail("生产环境接受了测试渠道 / Production accepted a test channel")
    assert isinstance(error.value.__cause__, BootstrapConfigError)
    assert "config.models.pay." in str(error.value.__cause__)


@pytest.mark.parametrize("profile", ["off", "mock", "unbound", "alipay", "dual"])
async def test_module_switch_and_workload_registry(
    tmp_path, config_dir, local, production, profile, monkeypatch
):
    enabled = profile != "off"
    mock = profile in ("mock", "dual")
    environ = {}
    if profile == "unbound":
        local.update(mode="prod", mock_enabled=False, credentials=[])
    if profile == "alipay":
        local.update(mode="prod", mock_enabled=False, callback_origin="https://pay.example")
        del local["credentials"]
        environ["NATIVE_PAY_CREDENTIALS"] = json.dumps([_alipay_credential()])
    values = ConfigFactory.values()
    values["modules"]["enabled"] = ["framework", "system", "infra", "member"]
    models = values["config"]["models"]
    if enabled:
        values["modules"]["enabled"].append("pay")
        models["pay"] = local
    if profile == "dual":
        # 用真实模块扫描和 DI 装配测试消费者，不加载商城业务实现。
        package = tmp_path / "pay_test_consumer"
        package.mkdir()
        (package / "__init__.py").touch()
        shutil.copyfile(CONTRACTS.parent / "trade/trade_consumer.py", package / "provider.py")
        (package / "module.toml").write_text(
            """name = "trade"
package = "pay_test_consumer"
requires = ["pay"]
scan_roots = []
definitions = ["provider:TradeConsumer"]
routers = []
resource_roots = []
required_message_keys = []
""",
            encoding="utf-8",
        )
        monkeypatch.syspath_prepend(tmp_path)
        modules = values["modules"]
        modules["packages"] = [name for name in modules["packages"] if name != "module_trade"] + [
            package.name
        ]
        modules["enabled"].append("trade")
    url = f"sqlite+aiosqlite:///{(tmp_path / 'startup.db').as_posix()}"
    models["database"].update(
        enabled=True,
        health_check_enabled=False,
        id_strategy="snowflake",
        snowflake_machine_id=673,
        sources=[dict(name="primary", role="primary", weight=100, pool=None, tls=None, url=url)],
    )
    models["security"].update(enabled=True)
    models["data_permission"].update(enabled=True)
    models["ip"].update(enabled=True, local_enabled=False, online_enabled=False)
    models["system"].update(
        workload_credential=secrets.token_hex(32),
        message_signing_key=secrets.token_hex(32),
        sms_callback_token=secrets.token_hex(32),
        allowed_origins=["http://testserver"],
    )
    values["log"].update(enable_file_overall=False, console_level="WARNING")
    selected = tuple(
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
            "Web 路由",
        }
    )
    app = StarterServer.create_app(
        base_dir=config_dir(values, prod=production),
        app_env=local["mode"],
        environ=environ,
        steps=selected,
    )
    engine = create_async_engine(url)
    tables = [PayAppDO.__table__, PayChannelDO.__table__] if enabled else []
    async with owned_tables(engine, tables=tables):
        if enabled:
            async with engine.begin() as conn:
                await conn.execute(
                    PayAppDO.__table__.insert().values(
                        id=1,
                        app_code="DEMO",
                        name="Demo",
                        status=0,
                        create_time=datetime(2026, 12, 20),
                        update_time=datetime(2026, 12, 20),
                    )
                )
                if profile == "dual":
                    await conn.execute(
                        PayAppDO.__table__.insert().values(
                            id=2,
                            app_code="TRADE",
                            name="Trade",
                            status=0,
                            create_time=datetime(2026, 12, 22),
                            update_time=datetime(2026, 12, 22),
                        )
                    )
        async with app.router.lifespan_context(app):
            context = app.state.application_context
            with context.execution():
                container = context.container
                workloads = container.get(SystemWorkloadService)
                expected = json.loads((CONTRACTS / "capabilities.json").read_text("utf-8"))
                if profile == "dual":
                    jobs = json.loads(
                        (CONTRACTS.parents[1] / "module_trade/contracts/jobs.json").read_bytes()
                    )
                    extra = jobs["dispatchExtension"]
                    expected[extra["capability"]]["resources"].update(extra["resources"])
                    assert {handler.app_code for handler in container.get(PayStartup).handlers} == {
                        "DEMO",
                        "TRADE",
                    }
                if enabled:
                    assert set(container.get(PayWorkloadCapabilities).capabilities()) == set(
                        expected
                    )
                for name, policy in expected.items():
                    actual = workloads.get_capability(name)
                    if enabled:
                        assert actual["source"] == policy["source"] == "module_pay"
                        assert actual["resources"] == {
                            table: frozenset(actions)
                            for table, actions in policy["resources"].items()
                        }
                        assert all(
                            "delete" not in operations
                            for operations in actual["resources"].values()
                        )
                    else:
                        assert actual is None
                assert (container.get_optional(PayStartup) is not None) == enabled
                _assert_routes(app, enabled=enabled, mock=mock)
                if enabled:
                    assert container.get(PaySettings).mode == local["mode"]
                    drivers = container.get(list[PayChannel])
                    assert sorted(driver.product.value for driver in drivers) == (
                        ["ALI_PC", "MOCK", "WX_NATIVE"] if mock else ["ALI_PC", "WX_NATIVE"]
                    )
                    assert (await container.get(PayAppMapper).by_code("DEMO")).status == 0
