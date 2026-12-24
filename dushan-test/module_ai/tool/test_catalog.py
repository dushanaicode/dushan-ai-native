import re
from copy import copy
from datetime import UTC, datetime
from pathlib import Path
from types import SimpleNamespace
from uuid import uuid4

import pytest
from fastapi import APIRouter
from fastapi.routing import APIRoute
from starlette.requests import HTTPConnection

from fixtures.config_factory import ConfigFactory
from framework.common.dates.date_utils import DateUtils
from framework.common.dates.datetime_options import DateTimeOptions
from framework.starter_ai.public import NormalizedCall, PreparedCall, PreviewSnapshot
from framework.starter_i18n.config.i18n_options import I18nOptions
from framework.starter_i18n.starter.i18n_starter import I18nStarter
from framework.starter_web.public import RequestContext, Result, RoutePolicy
from framework.starter_web.routing.published_routes import PublishedRoutes
from module_ai.controller.admin.tool.tool_controller import tool_router
from module_ai.framework.chat.action_receipt_builder import ActionReceiptBuilder
from module_ai.framework.tool.catalog_resource import CatalogResource
from module_ai.framework.tool.route_catalog import RouteCatalog
from module_ai.util.tool.argument_utils import ArgumentUtils


def test_every_published_staff_operation_is_reviewed(catalog):
    keys = {
        f"{method} {route.path}"
        for route in catalog.routes
        if isinstance(route, APIRoute)
        and route.path.startswith("/admin-api/")
        and route.endpoint.__module__ != "module_pay.controller.admin.notify.notify_controller"
        for method in route.methods
    }
    entries = CatalogResource().load()
    assert keys == catalog.details.keys()
    assert not keys - entries.keys()
    assert all(row.evaluated for row in catalog.details.values())
    assert sum(row.advice == "recommended" for row in catalog.details.values()) == 63
    assert all(
        not row.selectable_fields and row.parameter_schema is None
        for row in catalog.details.values()
        if row.advice == "locked"
    )
    assert all(
        route.advice == "locked" for route in catalog.details.values() if route.module == "ai"
    )
    assert catalog.details["GET /admin-api/im/service/workbench"].effect == "write"
    assert catalog.details["GET /admin-api/member/user/simple-page"].permission_mode == "any"
    assert catalog.details["GET /admin-api/system/dict/type/page"].roles == ("super_admin",)
    assert (
        catalog.details["GET /admin-api/system/auth/registration-enabled"].requires_identity
        is False
    )
    assert (
        catalog.details["POST /admin-api/system/permission/assign-role-menu"].advice
        == "not_recommended"
    )
    assert not set(catalog.arguments) - keys


def test_recommended_details_have_a_recommended_list(catalog):
    paths = {
        row.path
        for row in catalog.details.values()
        if row.advice == "recommended" and row.effect == "read"
    }
    # 审批实例的编号来自我的流程和待办任务，不提供通用列表。
    assert {"/admin-api/bpm/instance/my-page", "/admin-api/bpm/task/todo-page"} <= paths
    missing = {
        path
        for path in paths
        if path.endswith("/get")
        and path != "/admin-api/bpm/instance/get"
        and not any(
            path.removesuffix("get") + action in paths
            for action in ("page", "list", "simple-list", "simple-page")
        )
    }
    assert not missing


def test_home_examples_use_recommended_reads(catalog):
    home = (
        Path(__file__).resolve().parents[3]
        / "dushan-frontend/apps/web-ele/src/views/home/index.vue"
    )
    source = home.read_text(encoding="utf-8")
    groups = re.findall(r"codes: ([^}]+?), label: 'ai[.]home[.]", source)
    assert groups and len(groups) == source.count("label: 'ai.home.")
    operation = (home.parents[1] / "bpm/operation.ts").read_text(encoding="utf-8")
    ledger = re.search(r"export const ledger = (\[.*?\])", operation)[1]
    recommended = [
        set(row.permissions)
        for row in catalog.details.values()
        if row.advice == "recommended" and row.effect == "read"
    ]
    for group in groups:
        codes = set(re.findall(r"'([^']+)'", group.replace("ledger", ledger)))
        assert codes and codes in recommended


@pytest.mark.parametrize(
    "key,refs",
    [
        ("PUT /admin-api/system/user/update", {"deptId": "/admin-api/system/dept"}),
        ("PUT /admin-api/crm/receivable/settle", {}),
        ("PUT /admin-api/system/user/update-status", {"userId": "/admin-api/system/user"}),
    ],
)
def test_invalid_reference_coverage_fails_at_catalog_load(catalog, key, refs):
    entries = dict(CatalogResource().load())
    entries[key] = entries[key].model_copy(update={"references": refs})
    with pytest.raises(ValueError, match="references"):
        RouteCatalog(PublishedRoutes([catalog.endpoints[key]]), entries, catalog.i18n)


def test_reference_resources(catalog):
    entries = CatalogResource().load()
    assert (
        entries["POST /admin-api/infra/file/rename"].references["configId"]
        == "/admin-api/infra/file/config"
    )
    assert (
        entries["PUT /admin-api/infra/codegen/sync-from-db"].references["tableId"]
        == "/admin-api/infra/codegen/table"
    )
    assert entries["POST /admin-api/infra/websocket/send-to-user"].references["userId"] is None
    assert (
        entries["POST /admin-api/system/social/client/send-subscribe-message"].references["userId"]
        is None
    )
    assert (
        entries["POST /admin-api/pay/refund/create"].references["orderId"] == "/admin-api/pay/order"
    )
    assert entries["PUT /admin-api/crm/receivable/settle"].references["requestId"] is None


def test_staff_route_summaries(catalog):
    details = catalog.details
    for method in ("GET", "POST"):
        callback = details[f"{method} /admin-api/system/auth/social-callback"]
        assert callback.summary == "接收第三方登录授权结果"
    assert details["GET /admin-api/system/auth/password-policy"].summary == "查询登录密码规则"


def test_write_preview_labels(catalog):
    builder = ActionReceiptBuilder()
    builder.dates = DateUtils(
        ConfigFactory.build(DateTimeOptions, "datetime", timezone="Asia/Shanghai")
    )
    builder.resource = CatalogResource()
    options = ConfigFactory.build(
        I18nOptions,
        "i18n",
        resource_roots=[
            dict(path=f"module_{area}/definitions/i18n", scope=area, required=True)
            for area in ("ai", "system")
        ],
    )
    builder.translator = I18nStarter.initialize(
        options, base_dir=Path(__file__).resolve().parents[3] / "dushan-backend"
    )
    examples = {
        "POST /admin-api/system/announcement/create": ("body.status", "状态", "待发布"),
        "POST /admin-api/system/dept/create": ("body.status", "状态", "开启"),
        "POST /admin-api/member/tag/update-user-tag": ("body.action", "操作类型", "移出"),
    }
    connection = HTTPConnection({"type": "http", "headers": [(b"accept-language", b"zh-CN")]})
    with RequestContext.bind(connection, uuid4().hex, "127.0.0.1"):
        for key, detail in catalog.details.items():
            if detail.effect != "write" or detail.advice == "locked":
                continue
            spec = catalog.spec(detail)
            # 使用已发布的请求模型说明，只为预览填入样例值，不派发操作。
            values = {"path": {}, "query": {}, "body": None}
            for section, schema in spec.input_schema["properties"].items():
                fields = {}
                for name, prop in schema.get("properties", {}).items():
                    node = ArgumentUtils.branch(prop, 1, spec.input_schema.get("$defs", {}))
                    if node.get("format") == "date-time":
                        fields[name] = "2026-12-23T00:00:00"
                    else:
                        fields[name] = "remove" if name == "action" else 1
                values[section] = fields
            call = PreparedCall(
                spec=spec,
                policy_version=1,
                snapshot=PreviewSnapshot(
                    names=(),
                    related={},
                    removed={},
                    current={},
                    current_names={},
                    unread=(),
                    unchanged=(),
                ),
                normalized=NormalizedCall(
                    route_key=key, definition_hash=spec.definition_hash, **values
                ),
                argument_hash="a" * 64,
            )
            row = SimpleNamespace(
                id=1,
                route_key=key,
                definition_hash=spec.definition_hash,
                argument_hash=call.argument_hash,
                expires_at=datetime.now(UTC),
            )
            preview = builder.proposal(row, builder.with_snapshot(call, ())).preview
            for field in preview:
                assert "Enum" not in field.label and "参见" not in field.label, (key, field)
                assert "DataScope" not in field.label, (key, field)
            if key in examples:
                name, label, text = examples.pop(key)
                example = next(field for field in preview if field.field == name)
                assert (example.label, example.value_text) == (label, text)
    assert not examples


def test_english_name_is_display_only(catalog):
    key = "GET /admin-api/system/dept/post/page"
    entry = CatalogResource().load()[key]
    renamed = entry.model_copy(update={"name_en": "List job positions"})
    routes = PublishedRoutes([catalog.endpoints[key]])
    changed = RouteCatalog(routes, {key: renamed}, catalog.i18n)
    row = changed.details[key]
    assert row.to_response()["nameEn"] == renamed.name_en
    assert row.definition_hash == catalog.details[key].definition_hash
    assert changed.spec(row).summary == catalog.details[key].summary


def test_conditional_routes_and_unknowns(catalog, ordinary):
    assert set(catalog.details) - set(ordinary.details) == {
        "POST /admin-api/pay/order/mock-pay",
        "POST /admin-api/pay/demo-order/mock-pay",
    }
    assert set(ordinary.details) <= set(catalog.details)
    for key in ordinary.details:
        assert ordinary.details[key].definition_hash == catalog.details[key].definition_hash
    assert ordinary.catalog_hash != catalog.catalog_hash
    entries = dict(CatalogResource().load())
    key = "GET /admin-api/system/dept/post/page"
    entries.pop(key)
    reduced = RouteCatalog(type(catalog.routes)([catalog.endpoints[key]]), entries, catalog.i18n)
    row = reduced.details[key]
    assert not row.evaluated and row.effect == "write" and row.advice == "not_recommended"
    assert row.definition_hash != catalog.details[key].definition_hash
    assert row.name_en is None
    assert row.reason_zh and row.reason_en


def test_new_routes_and_catalog_errors(translations):
    router = APIRouter()

    @router.get("/admin-api/ai/future")
    @router.get("/admin-api/example/login")
    @router.get("/admin-api/example/open")
    @RoutePolicy.public()
    def pending() -> Result[bool]:
        raise AssertionError

    entries = RouteCatalog(PublishedRoutes(router.routes), {}, translations.catalog).details
    for key, row in entries.items():
        assert not row.evaluated and row.effect == "write"
        if key.endswith("/open"):
            assert row.advice == "not_recommended"
        else:
            assert row.advice == "locked" and row.initial_fields == ()
    with pytest.raises(ValueError, match="重复"):
        RouteCatalog(PublishedRoutes(router.routes * 2), {}, translations.catalog)

    @router.get("/admin-api/example/incomplete")
    def no_policy() -> Result[bool]:
        raise AssertionError

    with pytest.raises(ValueError, match="缺少访问策略"):
        RouteCatalog(PublishedRoutes(router.routes), {}, translations.catalog)


def test_tool_controller_permissions():
    for route in tool_router.routes:
        policy = getattr(route.endpoint, RoutePolicy.ATTRIBUTE)
        assert policy.roles == ("super_admin",) and policy.domain == "admin"
        assert policy.realm.value == "account" and policy.permission_mode == "all"
        assert policy.permissions == (
            ("ai:tool:query",)
            if route.path == "/tool/list"
            else ("ai:tool:query", "ai:tool:update")
        )


def member_catalog(catalog, entries):
    catalog = copy(catalog)
    member = catalog.details["GET /admin-api/member/user/page"]
    catalog.details = {}
    for suffix, summary in entries:
        path = f"/admin-api/member/{suffix}"
        key = "GET " + path
        catalog.details[key] = member.model_copy(
            update={"route_key": key, "path": path, "summary": summary}
        )
    catalog.endpoints = {key: SimpleNamespace(description="") for key in catalog.details}
    return catalog


def test_search_lists_first_and_discloses_remaining_names(catalog):
    member = catalog.details["GET /admin-api/member/user/page"]
    entries = [(f"a{i:02}/get", f"会员{i}") for i in range(9)]
    entries.extend((f"a{i:02}/page", f"会员{i}") for i in range(9, 17))
    entries.append(("user/page", member.summary))
    catalog = member_catalog(catalog, entries)
    rows = list(catalog.details.values())
    result = catalog.search(rows, "会员", 5)
    assert result.total == 18
    assert [spec.summary for spec in result.specs] == [f"会员{i}" for i in range(9, 14)]
    assert result.more == (
        "会员14",
        "会员15",
        "会员16",
        member.summary,
        *(f"会员{i}" for i in range(9)),
    )
    assert catalog.search(rows, member.summary, 1).specs[0].route_key == member.route_key


def test_search_more_deduplicates_before_limiting(catalog):
    entries = [(f"a{i:02}/page", f"会员{max(i, 2)}") for i in range(25)]
    catalog = member_catalog(catalog, entries)
    result = catalog.search(list(catalog.details.values()), "会员", 1)
    assert result.total == 25
    assert result.more == tuple(f"会员{i}" for i in range(2, 22))


def test_search_matches_english_names_but_returns_chinese(catalog):
    rows = [
        catalog.details[f"GET /admin-api/system/dept/post/{action}"] for action in ("get", "page")
    ]
    result = catalog.search(rows, "POSITIONS", 1)
    assert result.specs[0].summary == "获得岗位分页列表"
    assert result.more == ("获得岗位信息",)


def test_search_phrases(catalog):
    rows = [row for row in catalog.details.values() if row.advice != "locked"]
    for q, suffix in [
        ("岗位", "post/page"),
        ("岗位 数量", "post/page"),
        ("客户", "customer/page"),
        ("上周没跟进的客户", "customer/page"),
        ("POST PaGe", "post/page"),
    ]:
        found = catalog.search(rows, q, 5).specs
        assert any(item.route_key.endswith(suffix) for item in found), (q, found)
    assert not catalog.search(rows, "x_not_a_module_x", 5).specs
    assert (
        catalog.search(rows, "/admin-api/pay/refund/page", 1).specs[0].route_key
        == "GET /admin-api/pay/refund/page"
    )


def test_trade_reads_and_high_impact_writes_are_reviewed(catalog):
    for route in ("order/page", "order/get", "refund/page", "refund/get"):
        row = catalog.details["GET /admin-api/trade/" + route]
        assert (row.effect, row.advice) == ("read", "recommended")
        assert row.initial_fields
        for path in row.selectable_fields:
            assert not set(path.split(".")) & {
                "receiver",
                "deliveryTarget",
                "trackingNo",
                "memberId",
                "evidenceRef",
            }
    for key in (
        "POST /admin-api/im/service/message/send",
        "POST /admin-api/member/tag/update-user-tag",
        "PUT /admin-api/product/spu/update",
        "POST /admin-api/infra/file/rename",
    ):
        row = catalog.details[key]
        assert row.advice == "not_recommended" and row.reason_zh and row.reason_en


@pytest.mark.parametrize("locale", ["zh-CN", "en-US"])
def test_all_write_fields_have_business_labels(catalog, locale):
    from module_ai.framework.tool.field_values import FieldValues

    options = ConfigFactory.build(
        I18nOptions,
        "i18n",
        resource_roots=[dict(path="module_ai/definitions/i18n", scope="ai", required=True)],
    )
    translator = I18nStarter.initialize(
        options, base_dir=Path(__file__).resolve().parents[3] / "dushan-backend"
    )
    values = FieldValues(
        DateUtils(ConfigFactory.build(DateTimeOptions, "datetime", timezone="UTC")),
        translator,
        locale,
    )
    missing = set()
    options_seen = set()
    for key, row in catalog.details.items():
        if row.effect != "write" or row.advice == "locked":
            continue
        schema = row.parameter_schema

        def visit(node, level):
            if "$ref" in node:
                node = schema["$defs"][node["$ref"].split("/")[-1]]
            for branch in node.get("oneOf", node.get("anyOf", [])):
                visit(branch, level)
            if "items" in node:
                visit(node["items"], level)
            for name, prop in node.get("properties", {}).items():
                label = FieldValues.label(translator.catalog, locale, name, prop)
                if (
                    not label
                    or label == name
                    or label.startswith("ai.preview.")
                    or "Enum" in label
                    or (locale == "zh-CN" and label.isascii())
                ):
                    missing.add((key, name))
                node_value = prop
                if "$ref" in prop:
                    node_value = schema["$defs"][prop["$ref"].split("/")[-1]]
                for choice in node_value.get("anyOf", [node_value]):
                    variant = (
                        schema["$defs"][choice["$ref"].split("/")[-1]]
                        if "$ref" in choice
                        else choice
                    )
                    for option in variant.get("enum", []):
                        if isinstance(option, str):
                            text = translator.catalog.resolve(f"ai.option.{name}.{option}", locale)
                            assert text and text != option
                            assert values.text(name, variant, option) == text
                            options_seen.add((name, option))
                if level < 1:
                    visit(prop, level + 1)

        for part in schema["properties"].values():
            visit(part, 0)
    assert not missing
    assert len(options_seen) == 21


def test_read_timestamp_contract(catalog):
    from module_ai.util.tool.result_utils import ResultUtils

    missing = set()
    for key, row in catalog.details.items():
        if row.effect != "read" or row.advice == "locked":
            continue
        route = catalog.endpoints[key]
        if route.response_model is None:
            continue
        schema = route.response_model.model_json_schema(
            mode="serialization", by_alias=route.response_model_by_alias
        )
        for path, node in ResultUtils.fields(route, schema, row.sensitive_fields).items():
            if node.get("type") != "string" or not path.endswith(("At", "Time")):
                continue
            # 运行时长是“天、小时、分钟”文字。通知发布者快照只写身份信息，不产生登录时间戳。
            if (key, path) == ("GET /admin-api/infra/server/list", "py.runTime"):
                continue
            if key.startswith("GET /admin-api/system/notification/") and path.endswith(
                "publisherInfo.loginTime"
            ):
                continue
            if path not in row.datetime_fields:
                missing.add((key, path))
    assert not missing, sorted(missing)


def test_unique_action_names_and_payment_records(catalog):
    from collections import Counter

    from module_pay.controller.app.order.order_controller import order_router

    assert order_router.tags == ["支付单 / Payment records"]
    names = Counter(row.summary for row in catalog.details.values() if row.advice != "locked")
    assert {name for name, count in names.items() if count > 1} == set()
    for key, zh, en in (
        ("GET /admin-api/pay/order/page", "分页查询支付单", "List payment records"),
        ("POST /admin-api/pay/refund/create", "发起退款", "Create refund"),
        ("POST /admin-api/pay/refund/retry", "重新发起退款", "Retry refund"),
    ):
        row = catalog.details[key]
        assert (row.summary, row.name_en) == (zh, en)
    assert catalog.details["GET /admin-api/trade/order/get"].summary == "查看商城订单"
    assert catalog.details["GET /admin-api/trade/order/page"].summary == "分页查询商城订单"
    for key, row in catalog.details.items():
        if row.module == "pay" and row.advice != "locked":
            assert len(row.summary) >= 4 and " " in row.name_en, key
            if row.path.startswith("/admin-api/pay/order/") and not row.path.endswith("mock-pay"):
                assert "支付单 / Payment records" in row.tags


def test_required_update_fields_have_read_sources(catalog):
    from module_ai.framework.tool.catalog_entry import CatalogEntry
    from module_ai.framework.tool.field_values import FieldValues

    # 联系人只随客户详情返回。姓名和所属客户编号可核对，联系方式不对 AI 开放。
    customer = catalog.details["GET /admin-api/crm/customer/get"]
    assert {"id", "contacts[].id", "contacts[].name"} <= set(customer.selectable_fields)
    readable = {"/admin-api/crm/contact": {"customerId", "name"}}
    for row in catalog.details.values():
        if row.effect == "read" and row.advice != "locked":
            fields = readable.setdefault(CatalogEntry.resource(row.path), set())
            for path in row.selectable_fields:
                parts = (
                    path.removeprefix("items[].").removeprefix("[].").replace("[]", "").split(".")
                )
                fields.update(".".join(parts[:n]) for n in range(1, len(parts) + 1))

    def required(node, schema, prefix):
        if "items" in node:
            node = node["items"]
        if "$ref" in node:
            node = schema["$defs"][node["$ref"].split("/")[-1]]
        for name in node.get("required", ()):
            if name not in FieldValues.technical:
                yield prefix + name
                yield from required(node["properties"][name], schema, prefix + name + ".")

    missing = set()
    for key, row in catalog.details.items():
        if row.effect != "write" or row.advice == "locked" or not row.path.endswith("/update"):
            continue
        for section in row.parameter_schema["properties"].values():
            for name in required(section, row.parameter_schema, ""):
                if name not in readable[CatalogEntry.resource(row.path)]:
                    missing.add((key, name))
    assert missing == {
        ("PUT /admin-api/pay/channel/update", "credentialRef"),  # 支付凭据引用不提供给模型
        ("PUT /admin-api/crm/contact/update", "contactMethod"),  # 个人联系方式不提供给模型
    }
    assert {"imageUrls[]", "skus[].imageUrl"} <= set(
        catalog.details["GET /admin-api/product/spu/get"].selectable_fields
    )
    assert "coverUrl" in catalog.details["GET /admin-api/product/spu/get"].sensitive_fields


def test_generated_request_identifier_inventory_and_model_definitions(catalog):
    expected = {
        **{
            f"POST /admin-api/im/{path}": "requestId"
            for path in (
                "message/send",
                "service/claim",
                "service/end",
                "service/message/send",
                "service/transfer",
            )
        },
        "POST /admin-api/pay/demo-order/create": "requestKey",
        "POST /admin-api/pay/demo-order/refund": "bizRefundNo",
        "POST /admin-api/pay/refund/create": "bizRefundNo",
        "PUT /admin-api/crm/receivable/settle": "requestId",
        "PUT /admin-api/member/user/update-point": "bizId",
    }
    hidden = set()
    for key, detail in catalog.details.items():
        if detail.advice == "locked" or detail.effect != "write":
            continue
        spec = catalog.spec(detail)
        schema = detail.parameter_schema
        if "body" not in schema["properties"]:
            continue
        for original, visible in zip(
            ArgumentUtils.body_variants(schema),
            ArgumentUtils.body_variants(spec.input_schema),
            strict=True,
        ):
            for name in original["properties"].keys() - visible["properties"].keys():
                hidden.add((key, name))
                assert name not in visible.get("required", [])
            assert original["properties"].keys() >= visible["properties"].keys()
    assert hidden == set(expected.items())
    for path in (
        "im/message/send-result",
        "im/service/message/send-result",
        "bpm/instance/my-page",
    ):
        row = catalog.details[f"GET /admin-api/{path}"]
        assert "requestId" in catalog.spec(row).input_schema["properties"]["query"]["properties"]


def test_unlocked_integer_status_fields_have_value_keys(catalog):
    from module_ai.framework.tool.field_values import FieldValues

    def status_fields(node):
        # 直接遍历目录保留的 $defs，避免沿递归模型的 $ref 重复展开。
        for definition in node.get("$defs", {}).values():
            yield from status_fields(definition)
        for branch in node.get("oneOf", node.get("anyOf", [])):
            yield from status_fields(branch)
        if "items" in node:
            yield from status_fields(node["items"])
        for name, prop in node.get("properties", {}).items():
            if name == "status":
                yield prop
            yield from status_fields(prop)

    missing = []
    for key, row in catalog.details.items():
        if row.advice == "locked":
            continue
        definitions = row.parameter_schema.get("$defs", {})
        for prop in status_fields(row.parameter_schema):
            choices = prop.get("oneOf", prop.get("anyOf", [prop]))
            integer = any(
                ArgumentUtils.branch(choice, 1, definitions).get("type") == "integer"
                for choice in choices
            )
            if integer and not FieldValues.value_key(prop.get("description")):
                missing.append(key)
    assert not missing, missing


def test_announcement_save_status_explains_draft_only_and_keeps_enum(catalog):
    from module_ai.framework.tool.field_values import FieldValues

    for route in (
        "POST /admin-api/system/announcement/create",
        "PUT /admin-api/system/announcement/update",
    ):
        body = catalog.spec(catalog.details[route]).input_schema["properties"]["body"]
        description = body["properties"]["status"]["description"]
        assert "保存只接受草稿，已发布的公告不能直接修改" in description
        assert "参见 AnnouncementStatusEnum 枚举类" in description
        assert FieldValues.value_key(description) == "dict_label.system_announcement_status"


def test_every_distinct_read_record_type_declares_rows(catalog):
    from types import UnionType
    from typing import Annotated, Union, get_args, get_origin

    from module_ai.framework.tool.catalog_entry import CatalogEntry

    def record_type(tp):
        origin = get_origin(tp)
        if origin is Annotated or origin in (list, set, tuple):
            return record_type(get_args(tp)[0])
        if origin in (Union, UnionType):
            return frozenset(record_type(t) for t in get_args(tp) if t is not type(None))
        if hasattr(tp, "model_fields") and "items" in tp.model_fields:
            return record_type(tp.model_fields["items"].annotation)
        return tp

    groups = {}
    entries = CatalogResource().load()
    for route in catalog.routes:
        if not isinstance(route, APIRoute):
            continue
        for method in route.methods:
            key = f"{method} {route.path}"
            if key not in entries or entries[key].effect != "read":
                continue
            resource = CatalogEntry.resource(route.path)
            model = route.response_model
            # 文件下载无业务记录。其他结果含分页、自定义 items 和直接数组。
            if model is None:
                continue
            row = record_type(model.model_fields["data"].annotation)
            groups.setdefault(resource, {})[route.path] = (key, row)
    missing = []
    for resource, routes in groups.items():
        for action in ("get", "page", "list"):
            if resource + "/" + action in routes:
                _, main = routes[resource + "/" + action]
                break
        else:
            continue
        for key, row in routes.values():
            if row != main and "rows" not in entries[key].model_fields_set:
                missing.append(key)
    assert not missing, missing


@pytest.mark.parametrize(
    ("path", "name", "mapping"),
    [
        ("system/dept/create", "status", "1 开启，0 关闭"),
        ("member/group/create", "status", "1 开启，0 关闭"),
        ("product/category/create", "status", "1 开启，0 关闭"),
        ("member/sign-in/config/create", "status", "1 开启，0 关闭"),
        ("system/announcement/create", "status", "0 草稿，1 待发布，2 已发布，3 已过期"),
        ("member/tag/update-user-tag", "action", "add 打标，remove 移出"),
    ],
)
def test_model_enum_descriptions_leave_grants_unchanged(catalog, path, name, mapping):
    detail = catalog.details["POST /admin-api/" + path]
    original = detail.model_copy(deep=True)
    spec = catalog.spec(detail)
    prop = spec.input_schema["properties"]["body"]["properties"][name]
    assert prop["description"].endswith("可选值：" + mapping)
    assert detail == original and spec.definition_hash == original.definition_hash
    assert catalog.spec(detail) == spec
    if path == "system/dept/create":
        assert (
            detail.definition_hash
            == "2125e2ad21901918d6414ebbeb6209b1c820f850e8c282df8e946ae788300fc0"
        )


def test_enum_hints_in_nested_request_schemas(catalog):
    status = {"description": "状态，参见 StatusEnum"}
    schema = {
        "properties": {
            "path": {"properties": {"fixed": {**status, "const": 0}}},
            "query": {
                "properties": {"choice": {**status, "anyOf": [{"enum": [1]}, {"type": "null"}]}}
            },
            "body": {
                "properties": {
                    "nested": {"type": "array", "items": {"properties": {"status": status}}},
                    "item": {"$ref": "#/$defs/Pair"},
                }
            },
        },
        "$defs": {
            "Pair": {"properties": {"flags": {"type": "array", "items": {**status, "enum": [0]}}}}
        },
    }
    detail = catalog.details["POST /admin-api/system/dept/create"].model_copy(
        update={"parameter_schema": schema}
    )
    model = catalog.spec(detail).input_schema
    root = model["properties"]
    assert root["path"]["properties"]["fixed"]["description"].endswith("可选值：0 关闭")
    assert root["query"]["properties"]["choice"]["description"].endswith("可选值：1 开启")
    item = root["body"]["properties"]["nested"]["items"]
    assert item["properties"]["status"]["description"].endswith("可选值：1 开启，0 关闭")
    assert model["$defs"]["Pair"]["properties"]["flags"]["items"]["description"].endswith(
        "可选值：0 关闭"
    )
    assert "可选值" not in str(schema)


def test_missing_enum_labels_fail_on_load(monkeypatch, catalog, translations):
    from module_ai.framework.tool.field_values import FieldValues

    monkeypatch.setitem(FieldValues._value_keys, "StatusEnum", "ai.untranslated")
    route = catalog.endpoints["POST /admin-api/system/dept/create"]
    with pytest.raises(ValueError, match="ai.untranslated"):
        RouteCatalog(PublishedRoutes([route]), CatalogResource().load(), translations.catalog)


def test_catalog_without_member_routes_or_messages(catalog, core_catalog):
    assert "member" not in core_catalog.i18n.bundles["zh-CN"]
    assert all(row.module != "member" for row in core_catalog.details.values())
    key = "POST /admin-api/system/dept/create"
    assert core_catalog.spec(core_catalog.details[key]) == catalog.spec(catalog.details[key])


def test_search_refund_applications(catalog):
    routes = [row for row in catalog.details.values() if row.advice == "recommended"]
    result = catalog.search(routes, "退款申请", 5)
    assert {spec.summary for spec in result.specs} >= {"分页查询会员的退款申请", "查询退款申请详情"}
