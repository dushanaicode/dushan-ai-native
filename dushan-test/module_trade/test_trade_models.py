import json
import os
import re
import subprocess
import sys
from pathlib import Path

import pytest
from pydantic import ValidationError
from pydantic.json_schema import models_json_schema
from sqlalchemy import UniqueConstraint

from framework.starter_data_permission.core.data_permission_registry import DataPermissionRegistry
from framework.starter_web.public import Result
from module_trade.controller.vo import trade_req_vo, trade_resp_vo
from module_trade.controller.vo.trade_pay_event_vo import TradePayEvent
from module_trade.dal.dataobject.trade_order_do import TradeOrderDO
from module_trade.dal.dataobject.trade_order_log_do import TradeOrderLogDO
from module_trade.dal.dataobject.trade_refund_do import TradeRefundDO
from module_trade.definitions.constants import trade_job_constants
from module_trade.definitions.constants.error_code_constants import ErrorCodeConstants
from module_trade.definitions.constants.trade_menu_constants import TradeMenus
from module_trade.definitions.constants.trade_permission_constants import TradePermissions
from module_trade.job.trade_order_job import (
    TradeJobParameters,
    TradeOrderReceiveJob,
    TradeOrderReconcileJob,
)
from module_trade.spi.workload.trade_workload_capability_provider import (
    TradeWorkloadCapabilityProvider,
)

pytestmark = pytest.mark.unit
ROOT = Path(__file__).parent
BACKEND = ROOT.parents[1] / "dushan-backend"


def read(name):
    return json.loads((ROOT / "contracts" / f"{name}.json").read_text("utf-8"))


SAMPLES = [s for s in read("member") + read("admin") if "/trade/" in s["path"]]
MODELS = {
    s["path"]: (vars(trade_req_vo)[s["requestModel"]], vars(trade_resp_vo)[s["responseModel"]])
    for s in SAMPLES
}


def test_public_schemas_match_frozen_definitions():
    models = {TradePayEvent}
    for request, response in MODELS.values():
        models.update((request, response))
    assert len(MODELS) == 18
    _, schema = models_json_schema([(model, "validation") for model in models], by_alias=True)
    frozen = read("schema")["$defs"]
    for name, actual in schema["$defs"].items():
        assert actual == frozen[name], name
    for event in read("events"):
        assert TradePayEvent.model_validate(event).model_dump(mode="json") == event


@pytest.mark.parametrize("sample", SAMPLES + read("edges")["valid"], ids=lambda s: s["path"])
def test_real_vo_roundtrip(sample):
    req, resp = MODELS[sample["path"]]
    request = req.model_validate(sample["request"])
    assert request.model_dump(mode="json", by_alias=True, exclude_unset=True) == sample["request"]
    assert Result[resp].model_validate(sample["response"]).to_response() == sample["response"]
    for key in sample["response"]["data"]:
        incomplete = sample["response"]["data"].copy()
        del incomplete[key]
        with pytest.raises(ValidationError):
            resp.model_validate(incomplete)


@pytest.mark.parametrize(
    "case", [s for s in read("edges")["invalidRequests"] if s["path"] in MODELS]
)
def test_malformed_requests(case):
    req, _ = MODELS[case["path"]]
    with pytest.raises(ValidationError):
        req.model_validate(case["request"])


def test_constants_and_locales():
    messages = read("errors")
    for row in messages:
        error = vars(ErrorCodeConstants)[row["name"]]
        assert (error.code, error.message_key, error.description) == (
            row["code"],
            row["messageKey"],
            row["zhCN"],
        )
    for locale in ("zh-CN", "en-US"):
        path = BACKEND / f"module_trade/definitions/i18n/{locale}.json"
        assert json.loads(path.read_text("utf-8"))["trade"]["error"] == {
            row["messageKey"].split(".")[-1]: row[locale.replace("-", "")] for row in messages
        }
    for menu in read("menus"):
        permission = menu["permission"]
        if permission.startswith("pay:"):
            continue
        if permission:
            key = permission.removeprefix("trade:").upper().replace(":", "_")
            assert vars(TradePermissions)[key] == permission
        else:
            key = {"/trade": "ROOT", "order": "ORDER", "refund": "REFUND"}[menu["path"]]
        assert vars(TradeMenus)[key] == int(menu["id"])
    jobs = read("jobs")
    for name, value in jobs["constants"].items():
        assert vars(trade_job_constants)[name] == value
    assert [j["key"] for j in jobs["jobs"]] == [
        trade_job_constants.ORDER_RECONCILE,
        trade_job_constants.ORDER_RECEIVE,
    ]


def test_trade_deadline_seed_and_scope():
    jobs = read("jobs")
    assert jobs["constants"] == {
        "PAY_TIMEOUT_MINUTES": 15,
        "RECONCILE_INTERVAL_MINUTES": 1,
        "SCAN_BATCH_SIZE": 50,
    }
    cfg = jobs["config"]
    assert cfg["module"] == "system" and cfg["typeCode"] == "TRADE_DEADLINES"
    assert [(p["key"], p["initial"], p["min"], p["max"]) for p in cfg["params"]] == [
        ("trade.auto_receive_days", 14, 1, 90),
        ("trade.self_refund_days", 7, 1, 90),
    ]
    ids = {cfg["typeId"], *(param["id"] for param in cfg["params"])}
    assert len(ids) == 3 and not ids.intersection(
        row["id"] for row in [*read("menus"), jobs["payApp"], *jobs["jobs"]]
    )
    for path in (BACKEND / "sql").glob("*/*/*.sql"):
        if path.parent.name == "trade" or path.name.startswith("00_"):
            continue
        sql = path.read_text("utf-8")
        assert not ids.intersection(re.findall(r"\b[0-9]{14}\b", sql)), path
        assert cfg["typeCode"] not in sql and all(p["key"] not in sql for p in cfg["params"]), path

    seed = (BACKEND / "sql/mysql/trade/01_trade_data.sql").read_text("utf-8")
    assert f"({cfg['typeId']}, 'system', '商城交易时限', '{cfg['typeCode']}', 1," in seed
    for param in cfg["params"]:
        (line,) = [
            s for s in seed.splitlines() if s.startswith(f"({param['id']}, {cfg['typeId']},")
        ]
        assert f"'{param['key']}', '{param['initial']}'," in line
    for job in jobs["jobs"]:
        reads = {
            key: verbs for key, verbs in job["resources"].items() if key.startswith("infra_config_")
        }
        if job["key"] == trade_job_constants.ORDER_RECEIVE:
            assert reads == {"infra_config_type": ["select"], "infra_config_data": ["select"]}
        else:
            assert not reads


def test_trade_schema_and_mysql_export():
    models = {
        TradeOrderDO: {("order_no",), ("pay_order_id",)},
        TradeRefundDO: {("biz_refund_no",), ("order_id", "live_key"), ("pay_refund_id", "pay_key")},
        TradeOrderLogDO: {("order_id", "order_version"), ("event_no", "event_key")},
    }
    registry = DataPermissionRegistry(list(models))
    for model, unique in models.items():
        table = model.__table__
        assert (
            registry.require(table).public
            and table.comment
            and all(col.comment for col in table.columns)
        )
        assert {
            tuple(c.columns.keys()) for c in table.constraints if isinstance(c, UniqueConstraint)
        } == unique
        if model is not TradeOrderDO:
            (foreign,) = table.foreign_keys
            assert (foreign.parent.name, foreign.target_fullname) == ("order_id", "trade_order.id")
    # 按部署的独立进程与固定哈希种子导出，避免混入其他已加载模块的元数据。
    generated = subprocess.run(
        [
            sys.executable,
            "-B",
            "-m",
            "framework.starter_database.ddl",
            "--package",
            "module_trade",
            "--dialect",
            "mysql",
        ],
        cwd=BACKEND,
        env={**os.environ, "PYTHONHASHSEED": "0", "PYTHONIOENCODING": "utf-8"},
        stdout=subprocess.PIPE,
        text=True,
        encoding="utf-8",
        check=True,
    )
    shipped = BACKEND / "sql/mysql/trade/00_module_trade.sql"
    assert generated.stdout == shipped.read_text("utf-8")


def test_job_registration_and_least_privilege_match_contract():
    jobs = read("jobs")
    capabilities = TradeWorkloadCapabilityProvider().capabilities()
    assert set(capabilities) == {job["key"] for job in jobs["jobs"]}
    for handler, job in zip(
        (TradeOrderReconcileJob, TradeOrderReceiveJob), jobs["jobs"], strict=True
    ):
        definition = handler.__job__
        assert (
            definition.key,
            definition.capability,
            definition.source,
            definition.parameters,
        ) == (job["key"], job["capability"], jobs["source"], TradeJobParameters)
        assert capabilities[job["key"]] == dict(
            source=jobs["source"],
            additional_sources=(),
            resources={name: frozenset(actions) for name, actions in job["resources"].items()},
        )
