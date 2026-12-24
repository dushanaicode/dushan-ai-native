import ast
import json
import re
from pathlib import Path

import pytest
from pydantic.alias_generators import to_snake

# isort: split
from framework.common.exception.constants.global_error_code_constants import (
    GlobalErrorCodeConstants,
)
from framework.starter_web.public import Result
from module_pay.definitions.constants.error_code_constants import (
    ErrorCodeConstants as PayErrors,
)
from module_pay.definitions.constants.pay_permissions import PayPermissions

pytestmark = pytest.mark.unit
ROOT = Path(__file__).parent
BACKEND = ROOT.parents[2] / "dushan-backend"


def read(name):
    return json.loads((ROOT / f"{name}.json").read_text("utf-8"))


def test_all_json_files_are_readable():
    files = {file.stem for file in ROOT.glob("*.json")}
    assert {
        "admin",
        "member",
        "schema",
        "states",
        "errors",
        "jobs",
        "menus",
        "interfaces",
        "events",
        "edges",
    } <= files
    for name in files:
        assert read(name), name


@pytest.mark.parametrize(
    ("domain", "summary", "terminal"),
    [
        ("order", "OrderSummaryVO", {"CANCELLED", "REFUNDED"}),
        ("refund", "RefundSummaryVO", {"REJECTED", "SUCCESS"}),
    ],
)
def test_reachable_state_graph(domain, summary, terminal):
    contract = read("states")
    graph = contract[domain]
    states = set(graph["states"])
    schema = read("schema")["$defs"]
    assert graph["states"] == schema[summary]["properties"]["state"]["enum"]
    assert set(graph["terminal"]) == terminal
    starts = [e["to"] for e in graph["transitions"] if e["from"] is None]
    assert starts == [graph["initial"]]
    outgoing = set()
    seen = set()
    for edge in graph["transitions"]:
        source, target = edge["from"], edge["to"]
        assert source in states | {None} and target in states and source != target
        assert source not in terminal
        assert edge["actors"] and set(edge["actors"]) <= set(contract["ActorType"])
        assert edge["preconditions"] and all(s.strip() for s in edge["preconditions"])
        assert (source, edge["event"]) not in seen
        seen.add((source, edge["event"]))
        outgoing.add(source)
    assert states - outgoing == terminal
    reachable = {graph["initial"]}
    for _ in states:
        reachable |= {e["to"] for e in graph["transitions"] if e["from"] in reachable}
    assert reachable == states


def test_events_actors_and_stock_effects():
    data = read("states")
    schema = read("schema")["$defs"]
    log = schema["OrderLogVO"]["properties"]
    assert set(data["ActorType"]) == set(log["actorType"]["enum"])
    orders = data["order"]["transitions"]
    refunds = data["refund"]["transitions"]
    assert {e["event"] for e in orders + refunds} == set(log["action"]["enum"])
    assert {(e["from"], e["to"], e["event"]) for e in orders} == {
        (None, "WAIT_PAY", "CREATE"),
        ("WAIT_PAY", "CANCELLED", "CANCEL"),
        ("WAIT_PAY", "TO_FULFILL", "PAID"),
        ("TO_FULFILL", "FULFILLING", "CLAIM"),
        ("FULFILLING", "TO_FULFILL", "RELEASE"),
        ("FULFILLING", "SHIPPED", "SHIP"),
        ("FULFILLING", "COMPLETED", "COMPLETE"),
        ("SHIPPED", "COMPLETED", "RECEIVE"),
        ("SHIPPED", "COMPLETED", "AUTO_RECEIVE"),
        ("TO_FULFILL", "REFUNDED", "REFUNDED"),
        ("SHIPPED", "REFUNDED", "REFUNDED"),
        ("COMPLETED", "REFUNDED", "REFUNDED"),
    }
    assert {(e["from"], e["to"], e["event"]) for e in refunds} == {
        (None, "REQUESTED", "APPLY"),
        ("REQUESTED", "REJECTED", "REJECT"),
        ("REQUESTED", "APPROVED", "APPROVE"),
        ("APPROVED", "SUCCESS", "REFUNDED"),
    }
    actors = {
        "MEMBER": {"CREATE", "CANCEL", "RECEIVE", "APPLY"},
        "ADMIN": {
            "CANCEL",
            "CLAIM",
            "RELEASE",
            "SHIP",
            "COMPLETE",
            "APPROVE",
            "REJECT",
        },
        "JOB": {"CANCEL", "AUTO_RECEIVE"},
        "PAY_NOTICE": {"PAID", "REFUNDED"},
    }
    for edge in orders + refunds:
        expected = {k for k, v in actors.items() if edge["event"] in v}
        assert set(edge["actors"]) == expected
    changes = [e for e in orders + refunds if e["stock"] is not None]
    assert {(e["from"], e["event"], e["stock"]) for e in changes} == {
        (None, "CREATE", "reserve"),
        ("WAIT_PAY", "CANCEL", "release"),
        ("TO_FULFILL", "REFUNDED", "release"),
        ("FULFILLING", "SHIP", "consume"),
        ("FULFILLING", "COMPLETE", "consume"),
    }
    assert {(e["state"], e["event"]) for e in data["unchanged"]} == {
        ("WAIT_PAY", "REQUEST_CLOSE"),
        ("APPROVED", "RESUME"),
        ("APPROVED", "RETRY"),
        ("APPROVED", "SYNC"),
    }


def test_fulfillment_requires_no_active_refund():
    states = read("states")
    for step in states["order"]["transitions"]:
        if step["event"] in {"AUTO_RECEIVE", "CLAIM", "SHIP", "COMPLETE"}:
            blocked = step["blockedRefundStates"]
            assert blocked == ["REQUESTED", "APPROVED"]
            assert "无 " + "/".join(blocked) in step["preconditions"]
    for step in states["unchanged"]:
        if step["event"] in {"RESUME", "RETRY"}:
            assert step["actors"] == ["ADMIN"]
            checks = step["preconditions"]
            assert any("原号" in p and "biz_refund_no" in p for p in checks)
            if step["event"] == "RETRY":
                assert any("out_refund_no" in p for p in checks)
            else:
                assert checks == [
                    "双域权限，员工确认按原号继续退款，核当前订单和申请版本、批准日志及原额",
                    "支付主库按原号 biz_refund_no 已有记录只核对，含未知和在途。查询异常不得发起",
                    "仅查无记录且 PAID、实收时间一致、无复核、请求支付版本等于当前及批准版本时，退出交易事务后按原支付主单、原号、原额、批准原因码和批准支付版本继续首次建退",
                    "重读详情，以通知提交的终态为准",
                ]


def test_error_range_and_translations():
    errors = read("errors")
    for field in ("name", "code", "messageKey"):
        assert len({row[field] for row in errors}) == len(errors)
    for row in errors:
        assert type(row["code"]) is int and 1_008_000_000 <= row["code"] < 1_009_000_000
        assert row["messageKey"] == "trade.error." + row["name"].lower()
        assert row["zhCN"].strip() and row["enUS"].strip()
        assert row["zhCN"] != row["enUS"]

    # 扫描实际 ErrorCode 的字面量，包括框架，不能只比较已导入的模块或本批用到的编号。
    files = list(BACKEND.glob("module_*/definitions/constants/*.py"))
    files.extend(BACKEND.glob("framework/*/definitions/constants/*.py"))
    files.extend(BACKEND.glob("framework/common/exception/constants/*.py"))
    modules = set()
    for file in files:
        module = file.relative_to(BACKEND).parts[0]
        if module == "module_trade":
            continue
        for node in ast.walk(ast.parse(file.read_text("utf-8"))):
            if (
                isinstance(node, ast.Call)
                and isinstance(node.func, ast.Name)
                and node.func.id == "ErrorCode"
            ):
                modules.add(module)
                values = {kw.arg: kw.value for kw in node.keywords}
                code = ast.literal_eval(values["code"])
                assert not 1_008_000_000 <= code < 1_009_000_000, (
                    file,
                    node.lineno,
                    code,
                )
                key = ast.literal_eval(values["message_key"])
                assert not key.startswith("trade.error.")
    assert {
        "framework",
        "module_infra",
        "module_system",
        "module_member",
        "module_crm",
        "module_im",
        "module_pay",
        "module_product",
    } <= modules

    by_name = {row["name"]: (row["code"], row["zhCN"]) for row in errors}
    forbidden = GlobalErrorCodeConstants.FORBIDDEN
    by_name["ACCESS_DENIED"] = (forbidden.code, forbidden.description)
    for case in read("edges")["errors"]:
        result = Result.model_validate(case["response"])
        assert result.to_response() == case["response"]
        assert (result.code, result.message) == by_name[case["name"]]
        assert result.data is None and result.error is None


@pytest.mark.parametrize(
    "dialect",
    ["mysql", "tidb", "oceanbase", "postgresql", "opengauss", "kingbase", "dm"],
)
def test_reserved_ids_do_not_overlap_other_seeds(dialect):
    menus = read("menus")
    jobs = read("jobs")
    ids = [row["id"] for row in menus + [jobs["payApp"]] + jobs["jobs"]]
    assert len(set(ids)) == len(ids) == 16
    assert {int(row["id"]) for row in menus} == {
        10000000800001,
        *range(10000000800101, 10000000800109),
        *range(10000000800201, 10000000800204),
        10000000500305,
    }
    assert ids[-3:] == ["10800000020001", "10800000050001", "10800000050002"]

    root = BACKEND / "sql" / dialect
    files = [
        path
        for path in root.glob("*/*.sql")
        if path.parent.name != "trade" and not path.name.startswith("00_")
    ]
    assert len(files) >= 17
    existing = set()
    for path in files:
        sql = path.read_text("utf-8")
        # 支付自己的模拟按钮随支付菜单交付，限定文件、行首 ID 和权限，不能豁免该表的其他行。
        if path.relative_to(root).as_posix() == "pay/03_system_menu_data_pay.sql":
            sql = re.sub(
                r"(?m)^\(10000000500305,(?=[^\n]*'pay:order:mock-pay')",
                "(",
                sql,
                count=1,
            )
        used = set(re.findall(r"\b\d{14}\b", sql))
        reserved = {n for n in used if n.startswith("100000008")}
        collisions = used.intersection(ids) | reserved
        assert not collisions, (path, collisions)
        existing.update(used)
    assert {"10000000500301", "10600000020001", "10600000050001"} <= existing


def test_menu_tree_and_permissions_by_operation():
    rows = read("menus")
    menu = {r["id"]: r for r in rows}
    root = menu["10000000800001"]
    assert (root["parentId"], root["path"], root["sort"], root["kind"]) == (
        "0",
        "/trade",
        109000000,
        "group",
    )
    assert len({r["sort"] for r in rows}) == len(rows)
    assert {r["path"] for r in rows if r["kind"] == "page"} == {"order", "refund"}
    for row in rows:
        assert row["status"] == int(row["permission"] != "pay:order:mock-pay")
        assert row["dataPermission"] == 0
        if row["kind"] == "page":
            assert row["parentId"] == root["id"]
            assert row["component"] == f"trade/{row['path']}/index"
            assert row["componentName"] == "Trade" + row["path"].title()
        if row["kind"] == "action":
            assert not (row["path"] or row["component"] or row["componentName"])
            if row["id"] == "10000000500305":
                assert (row["parentId"], row["permission"]) == (
                    "10000000500301",
                    "pay:order:mock-pay",
                )
            else:
                parent = menu[row["parentId"]]
                assert parent["kind"] == "page"
                assert row["permission"].startswith(f"trade:{parent['path']}:")
        else:
            assert row["permission"] == ""

    for route in read("member"):
        assert route["permissions"] == [] and "conditionalPermissions" not in route
    required = set()
    payout = {"pay:order:query", "pay:refund:query", "pay:refund:create"}
    for route in read("admin"):
        _, _, module, resource, action = route["path"].split("/")
        base = {f"{module}:{resource}:query"}
        conditions = {}
        if resource == "refund":
            base.add("trade:order:query")
            if route["method"] == "POST":
                base.add("trade:refund:review")
            if action == "review":
                conditions = {"APPROVE": payout}
            if action in {"resume", "retry"}:
                base.update(payout)
            if action == "retry":
                base.add("pay:refund:retry")
        elif route["method"] == "POST":
            base.add(f"{module}:order:{action}")
            if action == "cancel":
                base.update({"pay:order:query", "pay:order:close"})
            if action == "claim":
                conditions = {
                    "EXPRESS": {"trade:order:ship"},
                    "MANUAL": {"trade:order:complete"},
                }
            if action == "release":
                conditions = {
                    "handover": {"trade:order:handover", "trade:order:claim"},
                    "handoverExpress": {"trade:order:ship"},
                    "handoverManual": {"trade:order:complete"},
                }
        assert set(route["permissions"]) == base
        required.update(base)
        if conditions:
            extra_codes = route["conditionalPermissions"]
            assert {k: set(v) for k, v in extra_codes.items()} == conditions
            for extra in conditions.values():
                required.update(extra)
        else:
            assert "conditionalPermissions" not in route
    actions = [r["permission"] for r in rows if r["kind"] == "action"]
    assert len(set(actions)) == len(actions) == 10
    trade = {p for p in required if p.startswith("trade:")}
    pay = {v for k, v in vars(PayPermissions).items() if k.isupper()}
    assert set(actions) == trade | {"pay:order:mock-pay"}
    assert required <= set(actions) | pay


@pytest.mark.parametrize(
    "case",
    read("edges")["releaseChecks"],
    ids=lambda c: c["case"],
)
def test_release_or_handover_before_registration(case):
    # 其余条件均满足，包括核对实收、无售后及相应履约权限。
    order = next(r for r in read("admin") if r["path"].endswith("/claim"))["response"]["data"]
    owner = case["operatorId"] == order["claimedBy"]
    assert case["canRelease"] == (
        not case["registered"] and (owner or case["hasHandoverPermission"])
    )
    if not owner and case["canRelease"]:
        sample = next(r for r in read("edges")["valid"] if r["path"].endswith("/release"))
        assert sample["response"]["message"] == "请先与原办理人确认没有寄出"
        detail = sample["response"]["data"]
        assert detail["state"] == "FULFILLING" and detail["claimedBy"] == case["operatorId"]
        assert detail["timeline"][:-2] == order["timeline"]
        release, claim = detail["timeline"][-2:]
        assert (release["action"], claim["action"]) == ("RELEASE", "CLAIM")
        assert release["actorId"] == claim["actorId"] == detail["claimedBy"]
        assert release["reason"] == sample["request"]["reason"] and release["reason"]


def test_payment_checks_approval_before_any_refund_write_or_send():
    api = read("interfaces")
    handler = api["PayNoticeHandler"]["verify_refund_approval"]
    assert list(handler["params"].items()) == [
        ("order_id", "Identifier"),
        ("biz_no", "RequestKey"),
        ("member_id", "Identifier"),
        ("biz_refund_no", "RequestKey"),
        ("amount_fen", "AmountFen"),
        ("currency", "Currency"),
        ("reason_code", "RefundReason"),
    ]
    assert handler["returns"] == "None"
    assert {k: v["code"] for k, v in handler["failures"].items()} == {
        "NOT_REFUNDABLE": PayErrors.NOT_REFUNDABLE.code,
        "FACT_MISMATCH": PayErrors.FACT_MISMATCH.code,
    }
    assert handler["paymentLocks"] == [
        "pay_order",
        "pay_attempt",
        "pay_receipt",
        "pay_refund (if present)",
    ]
    assert handler["tradeLocks"] == ["trade_order", "trade_refund"]
    create = api["PayRefundApi"]["create_refund"]
    retry = api["PayRefundApi"]["retry_refund"]
    assert create["beforePrepare"] == "verify_refund_approval"
    for method in (create, retry):
        assert method["beforeClaimSend"] == "verify_refund_approval"


def check_approval(row, order, intent, evidence):
    """仅比对锁内事实与固定意图，不模拟写库、发送或回调。"""
    if row["state"] != "APPROVED":
        raise ValueError("NOT_REFUNDABLE")
    if row["orderId"] != order["id"] or row["orderState"] != order["state"]:
        raise ValueError("FACT_MISMATCH")
    if any(row[key] != value for key, value in intent.items()):
        raise ValueError("FACT_MISMATCH")
    delivered = order["state"] in {"SHIPPED", "COMPLETED"}
    if delivered != (evidence is not None) or row["evidenceRef"] != evidence:
        raise ValueError("FACT_MISMATCH")


@pytest.mark.parametrize("phase", ["canResume", "canRetry"])
def test_reject_mismatched_refund_intent_before_payout(phase):
    edges = read("edges")
    snapshot = next(
        r["response"]["data"]
        for r in edges["valid"]
        if r["path"].endswith("/refund/get") and r["response"]["data"][phase]
    )
    admin = {r["path"]: r for r in read("admin")}
    member = {r["path"]: r for r in read("member")}
    payment = admin["/admin-api/pay/order/mock-pay"]["response"]["data"]
    approval = admin["/admin-api/trade/refund/review"]["request"]
    order = member["/app-api/trade/order/receive"]["response"]["data"]
    intent = {
        "payOrderId": payment["id"],
        "orderNo": payment["bizNo"],
        "memberId": payment["memberId"],
        "bizRefundNo": member["/app-api/trade/refund/apply"]["request"]["applyKey"],
        "amountFen": payment["receipts"][0]["amountFen"],
        "currency": payment["receipts"][0]["currency"],
        "reasonCode": approval["reasonCode"],
    }
    check_approval(snapshot, order, intent, approval["evidenceRef"])
    for case in edges["invalidRefundApprovals"]:
        changed = snapshot | case["change"]
        with pytest.raises(ValueError, match=f"^{case['error']}$"):
            check_approval(changed, order, intent, approval["evidenceRef"])


def test_job_constants_and_capabilities():
    config = read("jobs")
    assert config["constants"] == {
        "PAY_TIMEOUT_MINUTES": 15,
        "RECONCILE_INTERVAL_MINUTES": 1,
        "SCAN_BATCH_SIZE": 50,
    }
    assert config["config"] == {
        "module": "system",
        "typeCode": "TRADE_DEADLINES",
        "typeId": "10800000010001",
        "params": [
            {
                "id": "10800000030001",
                "key": "trade.auto_receive_days",
                "initial": 14,
                "min": 1,
                "max": 90,
            },
            {
                "id": "10800000030002",
                "key": "trade.self_refund_days",
                "initial": 7,
                "min": 1,
                "max": 90,
            },
        ],
    }
    app = config["payApp"]
    assert (app["appCode"], app["status"], app["version"]) == ("TRADE", 0, 1)
    assert (config["source"], config["parameterModel"]) == (
        "module_trade",
        "TradeJobParameters",
    )
    seed = config["seed"]
    assert seed["handlerParam"] == seed["parameters"] == {}
    assert (
        seed["status"],
        seed["maxInstances"],
        seed["timeoutSeconds"],
        seed["retryCount"],
    ) == (1, 1, 300, 0)
    reconcile, receive = config["jobs"]
    assert (reconcile["key"], reconcile["cron"], reconcile["state"]) == (
        "trade.order.reconcile",
        "* * * * *",
        "WAIT_PAY",
    )
    assert (receive["key"], receive["cron"], receive["state"]) == (
        "trade.order.receive",
        "0 * * * *",
        "SHIPPED",
    )
    read_only, update, append = ["select"], ["select", "update"], ["insert", "select"]
    stock = {"product_spu": update, "product_sku": update}
    trade = {"trade_order": update, "trade_order_log": append}
    shared = trade | {"pay_app": read_only, "pay_order": read_only}
    assert reconcile["capability"] == reconcile["key"]
    assert receive["capability"] == receive["key"]
    assert reconcile["resources"] == shared | stock
    assert receive["resources"] == shared | {
        "trade_refund": read_only,
        "infra_config_type": read_only,
        "infra_config_data": read_only,
    }
    extension = config["dispatchExtension"]
    assert (extension["source"], extension["capability"]) == (
        "module_pay",
        "pay.notice.dispatch",
    )
    assert extension["resources"] == trade | stock | {"trade_refund": update}


def test_module_boundaries():
    api = read("interfaces")
    assert api["types"]["AppCode"] == ["DEMO", "TRADE"]
    assert api["types"]["FulfillmentType"] == read("states")["FulfillmentType"]
    stock = api["ProductStockApi"]
    assert set(stock) == {"reserve", "release", "consume"}
    assert stock["reserve"]["returns"] == "ProductStockRespDTO"
    assert list(stock["reserve"]["params"]) == [
        "spu_id",
        "sku_id",
        "spu_version",
        "expected_unit_price_fen",
        "quantity",
        "fulfillment_type",
    ]
    for name in ("release", "consume"):
        assert list(stock[name]["params"]) == ["spu_id", "sku_id", "quantity"]
        assert stock[name]["returns"] == "None"
    for operation in stock.values():
        assert operation["requires"] and operation["failures"]
    assert set(api["PayOrderApi"]) == {
        "create_order",
        "lock_business",
        "get_order",
        "close_order",
    }
    assert set(api["PayRefundApi"]) == {
        "create_refund",
        "get_refund",
        "get_by_business",
        "retry_refund",
    }
    for interface in ("PayOrderApi", "PayRefundApi"):
        for method in api[interface].values():
            assert method["params"]["app_code"] == "AppCode"
            assert method["requires"] and method["returns"]
    handler = api["PayNoticeHandler"]
    assert handler["app_code"] == "AppCode"
    for method, result in (("is_applied", "bool"), ("handle", "None")):
        assert handler[method]["params"] == {"event": "PayEvent"}
        assert handler[method]["returns"] == result
    for event in read("events"):
        assert {to_snake(name) for name in event} == api["PayEvent"].keys()
