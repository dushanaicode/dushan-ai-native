import json
import secrets
import tomllib
from datetime import datetime
from graphlib import TopologicalSorter
from pathlib import Path

import pytest
from fastapi.routing import APIRoute
from sqlalchemy.ext.asyncio import create_async_engine

from fixtures.config_factory import ConfigFactory
from fixtures.database_fixtures import owned_tables
from framework.common.exception import ConfigurationException
from framework.starter_module.config.module_settings import ModuleSettings
from framework.starter_module.core.module_loader import ModuleLoader
from framework.starter_security.public import SecurityRealm
from framework.starter_web.public import AccessLogPolicy, RoutePolicy
from module_infra.api.config.config_api import ConfigApi
from module_infra.dal.dataobject.config.infra_config_data_do import InfraConfigDataDO
from module_infra.dal.dataobject.config.infra_config_type_do import InfraConfigTypeDO
from module_pay.dal.dataobject.pay_app_do import PayAppDO
from module_pay.dal.dataobject.pay_channel_do import PayChannelDO
from module_trade.service.trade_query_service import TradeQueryService
from server.bootstrap.bootstrap_step_spec import APP_BOOTSTRAP_STEPS
from server.starter_server import StarterServer

pytestmark = pytest.mark.unit
ROOT = Path(__file__).parent
ENABLED = ("framework", "system", "infra", "member", "pay", "product", "trade")


def test_trade_is_opt_in_with_explicit_dependencies():
    settings = ConfigFactory.build(ModuleSettings, "modules")
    assert "module_trade" in settings.packages and "trade" not in settings.enabled
    backend = ROOT.parents[1] / "dushan-backend"
    manifests = [
        tomllib.loads((backend / pkg / "module.toml").read_text("utf-8"))
        for pkg in settings.packages
    ]
    deps = {manifest["name"]: manifest["requires"] for manifest in manifests}
    assert "infra" in deps["trade"]
    assert set(TopologicalSorter(deps).static_order()) == set(deps)
    for missing in ("infra", "pay", "product"):
        with pytest.raises(ConfigurationException):
            ModuleLoader.load(
                settings.model_copy(update={"enabled": tuple(s for s in ENABLED if s != missing)})
            )


async def test_trade_bootstrap_routes_authorization_and_di(config_dir, tmp_path):
    values = ConfigFactory.values()
    values["modules"]["enabled"] = list(ENABLED)
    values["log"].update(enable_file_overall=False, console_level="WARNING")
    models = values["config"]["models"]
    models["pay"] = json.loads(
        (ROOT.parent / "module_pay/contracts/local-config.json").read_text("utf-8")
    )
    url = f"sqlite+aiosqlite:///{(tmp_path / 'startup.db').as_posix()}"
    models["database"].update(
        enabled=True,
        health_check_enabled=False,
        id_strategy="snowflake",
        snowflake_machine_id=793,
        sources=[dict(name="primary", role="primary", weight=100, pool=None, tls=None, url=url)],
    )
    models["security"].update(enabled=True)
    models["data_permission"].update(enabled=True)
    models["ip"].update(enabled=False, local_enabled=False, online_enabled=False)
    models["system"].update(
        workload_credential=secrets.token_hex(32),
        message_signing_key=secrets.token_hex(32),
        sms_callback_token=secrets.token_hex(32),
        allowed_origins=["http://testserver"],
    )
    steps = tuple(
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
        base_dir=config_dir(values), app_env="dev", environ={}, steps=steps
    )
    engine = create_async_engine(url)
    async with owned_tables(
        engine,
        tables=[
            PayAppDO.__table__,
            PayChannelDO.__table__,
            InfraConfigTypeDO.__table__,
            InfraConfigDataDO.__table__,
        ],
    ):
        async with engine.begin() as conn:
            audit = dict(create_time=datetime(2026, 12, 22), update_time=datetime(2026, 12, 22))
            await conn.execute(
                InfraConfigTypeDO.__table__.insert().values(
                    id=1,
                    module="system",
                    code="TRADE_DEADLINES",
                    name="商城交易时限",
                    status=1,
                    **audit,
                )
            )
            await conn.execute(
                InfraConfigDataDO.__table__.insert(),
                [
                    dict(
                        id=2,
                        type_id=1,
                        key="trade.auto_receive_days",
                        name="收货",
                        value="14",
                        **audit,
                    ),
                    dict(
                        id=3,
                        type_id=1,
                        key="trade.self_refund_days",
                        name="售后",
                        value="7",
                        **audit,
                    ),
                ],
            )
            await conn.execute(
                PayAppDO.__table__.insert().values(
                    id=1,
                    app_code="DEMO",
                    name="Demo",
                    status=0,
                    create_time=datetime(2026, 12, 22),
                    update_time=datetime(2026, 12, 22),
                )
            )
            await conn.execute(
                PayAppDO.__table__.insert().values(
                    id=2, app_code="TRADE", name="Trade", status=0, **audit
                )
            )
        async with app.router.lifespan_context(app):
            context = app.state.application_context
            with context.execution(), app.state.database.scope(account_id="11"):
                query = context.container.get(TradeQueryService)
                assert query.orders and query.logs and query.refunds
                config = context.container.get(ConfigApi)
                assert query.config is config
                assert await query.days("trade.auto_receive_days") == 14
                assert await query.days("trade.self_refund_days") == 7
                await config.update_value("system", "trade.auto_receive_days", "2")
                assert await query.days("trade.auto_receive_days") == 2
            expected = {}
            for domain in ("admin", "member"):
                for row in json.loads((ROOT / "contracts" / f"{domain}.json").read_text("utf-8")):
                    if "/trade/" in row["path"]:
                        expected[row["method"], row["path"]] = RoutePolicy(
                            realm=SecurityRealm.ACCOUNT,
                            domain=domain,
                            permissions=tuple(row["permissions"]),
                        )
            actual = {}
            for route in app.routes:
                if isinstance(route, APIRoute) and route.path.startswith(
                    ("/admin-api/trade/", "/app-api/trade/")
                ):
                    assert not vars(route.endpoint)[AccessLogPolicy.ATTRIBUTE].enabled
                    assert len(route.tags) == 1
                    for method in route.methods:
                        actual[method, route.path] = vars(route.endpoint)[RoutePolicy.ATTRIBUTE]
            assert actual == expected and len(actual) == 18
