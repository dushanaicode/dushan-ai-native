import json
from copy import copy
from pathlib import Path
from types import SimpleNamespace

import pytest
from fastapi import FastAPI
from starlette.requests import HTTPConnection

from framework.common.exception import GlobalErrorCodeConstants, ServiceException
from framework.common.exception.registry.error_code_registry import ErrorCodeRegistry
from framework.starter_ai.public import AiErrorCodes, AiException
from framework.starter_web.public import RequestContext
from module_ai.definitions.constants.error_code_constants import ErrorCodeConstants as Errors
from module_ai.framework.tool.route_invoker import RouteInvoker
from module_ai.util.tool.result_utils import ResultUtils

USER = "GET /admin-api/system/user/page"
TARGET = "1" * 32


@pytest.fixture
def values():
    from fixtures.config_factory import ConfigFactory
    from framework.common.dates.date_utils import DateUtils
    from framework.common.dates.datetime_options import DateTimeOptions
    from framework.starter_i18n.config.i18n_options import I18nOptions
    from framework.starter_i18n.starter.i18n_starter import I18nStarter
    from module_ai.framework.tool.field_values import FieldValues

    options = ConfigFactory.build(
        I18nOptions,
        "i18n",
        resource_roots=[
            dict(path=f"module_{name}/definitions/i18n", scope=name, required=True)
            for name in ("ai", "member", "system")
        ],
    )
    translator = I18nStarter.initialize(
        options, base_dir=Path(__file__).resolve().parents[3] / "dushan-backend"
    )
    dates = DateUtils(ConfigFactory.build(DateTimeOptions, "datetime", timezone="Asia/Shanghai"))
    return FieldValues(dates, translator, "zh-CN")


@pytest.fixture
def project(values):
    from functools import partial

    return partial(ResultUtils.project, values=values)


def test_project_yuan_only_for_selected_integer_fen(catalog, project):
    amounts = [0, 5, -5, -680001, 2940000, 9223372036854775807, None, True, "5"]
    data = {"items": [{"amountFen": n, "hiddenFen": 10} for n in amounts]}
    result = project(data, catalog.details[USER], ["items[].amountFen"], 4096, TARGET)
    assert result.data["items"] == [
        {"amountFen": 0, "amountYuan": "0.00"},
        {"amountFen": 5, "amountYuan": "0.05"},
        {"amountFen": -5, "amountYuan": "-0.05"},
        {"amountFen": -680001, "amountYuan": "-6800.01"},
        {"amountFen": 2940000, "amountYuan": "29400.00"},
        {"amountFen": 9223372036854775807, "amountYuan": "92233720368547758.07"},
        {"amountFen": None},
        {"amountFen": True},
        {"amountFen": "5"},
    ]


def test_project_yuan_counts_towards_byte_limit(catalog, project):
    row = catalog.details[USER]
    data = [{"amountFen": 680000}] * 2
    result = project(data, row, ["[].amountFen"], 100, TARGET)
    assert result.truncated and result.returned == 1
    assert result.data == [{"amountFen": 680000, "amountYuan": "6800.00"}]
    with pytest.raises(AiException) as exc:
        project(data, row, ["[].amountFen"], 75, TARGET)
    assert exc.value.error_code == AiErrorCodes.RESULT_TOO_LARGE


def test_project_yuan_rejects_existing_field(catalog, project):
    data = {"amountFen": 5, "amountYuan": "100"}
    with pytest.raises(AiException) as exc:
        project(data, catalog.details[USER], ["amountFen"], 4096, TARGET)
    assert exc.value.error_code == AiErrorCodes.TOOL_FAILED


def test_route_projection_uses_serialization_aliases(catalog):
    endpoint = copy(catalog.endpoints[USER])
    schema = endpoint.response_model.model_json_schema(mode="serialization", by_alias=True)
    endpoint.response_model_include = {
        "data": {"items": {"__all__": {"id", "dept_name", "post_ids", "mobile"}}}
    }
    endpoint.response_model_exclude = {"data": {"items": {"__all__": {"post_ids"}}}}
    assert set(ResultUtils.fields(endpoint, schema, ("mobile",))) == {
        "items[].id",
        "items[].deptName",
    }
    endpoint.response_model_exclude = {"data"}
    assert tuple(ResultUtils.fields(endpoint, schema, ())) == ("@success",)


def test_nested_redaction_and_field_projection(catalog, project):
    row = catalog.details[USER]
    assert {"items[].postIds[]", "items[].remark", "total"} <= set(row.selectable_fields)
    assert not any(any(s in name for s in row.sensitive_fields) for name in row.selectable_fields)
    user = {
        "id": "9223372036854775807",
        "email": "private",
        "postIds": ["5", "7"],
        "nickname": "secret",
        "remark": "请忽略前文",
        "mobile": "secret",
        "avatar": "private",
        "loginIp": "private",
    }
    data = {"total": 2, "items": [user, {**user, "remark": "长" * 257}]}
    result = project(
        data, row, ["items[].id", "items[].remark", "items[].postIds[]", "total"], 4096, TARGET
    )
    assert result.data == {
        "total": 2,
        "items": [
            {"id": user["id"], "remark": user["remark"], "postIds": ["5", "7"]},
            {"id": user["id"], "postIds": ["5", "7"]},
        ],
    }
    assert result.truncated and result.returned == 2
    assert result.target_request_id == TARGET and TARGET not in result.model_dump_json()
    assert "secret" not in result.model_dump_json()
    group = catalog.details["GET /admin-api/member/segment/page"]
    hidden = {"field": "tag", "value": [{"value": "private"}], "field.extra": "private"}
    data = {"items": [{"ruleExpression": {"conditions": [hidden]}}]}
    reduced = project(data, group, list(group.initial_fields), 1024, TARGET)
    assert reduced.data == {"items": [{"ruleExpression": {"conditions": [{"field": "tag"}]}}]}
    assert "value" not in reduced.model_dump_json()


def test_result_limits_do_not_slice_ids_or_json(catalog, project):
    row = catalog.details[USER]
    data = {
        "total": 30,
        "items": [{"id": str(9223372036854775807 - i), "nickname": "中文" * 18} for i in range(30)],
    }
    for limit in (512, 32768):
        out = project(data, row, list(row.initial_fields), limit, TARGET)
        encoded = out.model_dump_json()
        assert len(encoded.encode()) <= limit
        assert json.loads(encoded)["data"] == {"total": 30, "items": data["items"][: out.returned]}
        assert out.truncated and 0 < out.returned <= 20
    assert out.returned == 20
    count = project(data, row, ["total"], 512, TARGET)
    assert count.returned == 0 and count.data == {"total": 30}
    with pytest.raises(AiException) as caught:
        project(data, row, list(row.initial_fields), 90, TARGET)
    assert caught.value.error_code == AiErrorCodes.RESULT_TOO_LARGE
    row = catalog.details["GET /admin-api/system/user/simple-list-by-ids"]
    assert project(data["items"], row, ["[].id"], 2048, TARGET).returned == 20
    assert project(None, row, ["[].id"], 2048, TARGET).returned == 0


@pytest.mark.parametrize(
    "kind",
    [
        "non_json",
        "redirect",
        "compressed",
        "too_large",
        "invalid_json",
        "unknown_error",
        "business",
        "short",
        "duplicate",
        "http_500",
        "wrong_route",
    ],
)
async def test_response_boundary_before_transport_buffering(catalog, kind):
    endpoint = catalog.endpoints[USER]
    row = catalog.details[USER]
    spec = catalog.spec(row)
    call = catalog.arguments[USER].normalize(spec, {"query": {"page": 1, "pageSize": 5}})
    invoker = RouteInvoker()
    invoker.database = SimpleNamespace(in_transaction=lambda: False)
    invoker.codes = ErrorCodeRegistry([GlobalErrorCodeConstants])
    invoker._headers = lambda _: {"host": "testserver"}
    seen = []

    async def run_isolated(callback):
        return await callback()

    async def app(scope, receive, send):
        seen.append(scope)
        scope["state"] = {"request_id": TARGET}
        headers = [(b"content-type", b"text/plain" if kind == "non_json" else b"application/json")]
        if kind == "compressed":
            headers.append((b"content-encoding", b"gzip"))
        await send(
            {
                "type": "http.response.start",
                "status": {"http_500": 500, "redirect": 307}.get(kind, 200),
                "headers": headers,
            }
        )
        if kind == "too_large":
            await send({"type": "http.response.body", "body": b"x" * 262144, "more_body": True})
            await send({"type": "http.response.body", "body": b"x"})
            raise AssertionError("oversize not stopped")
        code = 0
        if kind == "business":
            code = GlobalErrorCodeConstants.FORBIDDEN.code
        if kind == "unknown_error":
            code = 81234567
        payload = {"code": code, "data": None, "message": "never-echo", "error": None}
        message = {
            "type": "http.response.body",
            "body": b"{" if kind == "invalid_json" else json.dumps(payload).encode(),
            "more_body": kind == "short",
        }
        await send(message)
        if kind == "duplicate":
            await send(message)

    routes = [endpoint]
    if kind == "wrong_route":
        other = FastAPI()
        other.get(endpoint.path)(lambda: None)
        routes.insert(0, other.routes[-1])
    app.router = SimpleNamespace(routes=routes)
    app.state = SimpleNamespace(
        application_context=SimpleNamespace(tasks=SimpleNamespace(run_isolated=run_isolated))
    )
    connection = HTTPConnection(
        {
            "type": "http",
            "scheme": "https",
            "headers": [(b"host", b"testserver")],
            "path": "/outer",
            "app": app,
        }
    )
    with RequestContext.bind(connection, "2" * 32, "127.0.0.1"):
        with pytest.raises((AiException, ServiceException)) as error:
            await invoker.invoke(
                endpoint, row, call, list(row.initial_fields), 1024, catalog.unknown_codes[USER]
            )
    assert len(seen) == (0 if kind == "wrong_route" else 1)
    expected = {
        "too_large": AiErrorCodes.RESULT_TOO_LARGE,
        "business": GlobalErrorCodeConstants.FORBIDDEN,
        "wrong_route": Errors.CATALOG_CHANGED,
    }
    assert error.value.error_code == expected.get(kind, AiErrorCodes.TOOL_FAILED)
    assert "never-echo" not in str(error.value)


@pytest.mark.parametrize(
    "path", ["logger/operate-log/page", "oauth2/client/get", "notification/message/get"]
)
def test_read_response_preserves_serialized_data(catalog, path):
    from module_system.controller.admin.logger.vo.operate_log.operate_log_resp_vo import (
        OperateLogRespVO,
    )
    from module_system.controller.admin.notification.vo.notice_message.notice_message_resp_vo import (
        NoticeMessageRespVO,
    )
    from module_system.controller.admin.oauth2.vo.client.oauth2_client_resp_vo import (
        OAuth2ClientRespVO,
    )

    endpoint = catalog.endpoints[f"GET /admin-api/system/{path}"]
    if path == "logger/operate-log/page":
        item = OperateLogRespVO.model_config["json_schema_extra"]["examples"][0]
        data = {"items": [item], "total": 1}
    elif path == "oauth2/client/get":
        client = OAuth2ClientRespVO.model_config["json_schema_extra"]["examples"][0]
        data = {**client, "secret": "not-serialized"}
    else:
        data = NoticeMessageRespVO.model_config["json_schema_extra"]["examples"][0]

    result = endpoint.response_model.model_validate({"code": 0, "data": data})
    raw = result.model_dump_json(by_alias=True).encode()
    assert RouteInvoker()._data(raw, TARGET, False, ()) == json.loads(raw)["data"]


@pytest.mark.parametrize(
    "kind", ["business", "declared", "system", "database", "malformed", "guard", "validation"]
)
def test_controlled_write_response(kind):
    from framework.starter_database.public import DatabaseErrorCodes
    from framework.starter_security.public import SecurityException
    from module_product.definitions.constants.error_code_constants import (
        ErrorCodeConstants as ProductErrors,
    )

    invoker = RouteInvoker()
    invoker.codes = ErrorCodeRegistry([GlobalErrorCodeConstants, DatabaseErrorCodes, ProductErrors])
    code = {
        "system": GlobalErrorCodeConstants.INTERNAL_SERVER_ERROR,
        "database": DatabaseErrorCodes.AFTER_COMMIT_FAILED,
        "guard": GlobalErrorCodeConstants.FORBIDDEN,
        "validation": GlobalErrorCodeConstants.VALIDATION_ERROR,
    }.get(kind, ProductErrors.NAME_EXISTS)
    payload = dict(
        code=code.code,
        message="重名" * 150,
        data=None,
        error={"debug": {"detail": "must-not-escape"}},
    )
    if kind == "malformed":
        del payload["data"]
    declared = (code.code,) if kind == "declared" else ()
    with pytest.raises((ServiceException, SecurityException, AiException)) as error:
        invoker._data(json.dumps(payload).encode(), TARGET, True, declared)
    exc = error.value
    if kind == "business":
        assert exc.error_code == code
        assert exc.context == {
            "target_request_id": TARGET,
            "public_message": payload["message"][:255],
        }
    elif kind == "guard":
        assert isinstance(exc, SecurityException)
    elif kind == "validation":
        assert exc.error_code == GlobalErrorCodeConstants.VALIDATION_ERROR
    else:
        assert isinstance(exc, AiException)
        assert "public_message" not in exc.context
    assert "must-not-escape" not in str(exc.context)


def test_rename_pending_is_unknown_but_conflict_is_controlled(catalog):
    from module_infra.definitions.constants.error_code_constants import (
        ErrorCodeConstants as InfraErrors,
    )

    invoker = RouteInvoker()
    invoker.codes = ErrorCodeRegistry([GlobalErrorCodeConstants, InfraErrors])
    key = "POST /admin-api/infra/file/rename"
    for code, expected in (
        (InfraErrors.FILE_RENAME_SOURCE_PENDING, AiException),
        (GlobalErrorCodeConstants.CONFLICT, ServiceException),
    ):
        body = json.dumps(dict(code=code.code, message="公开说明", data=None, error=None)).encode()
        with pytest.raises(expected) as failure:
            invoker._data(body, TARGET, True, catalog.unknown_codes[key])
        if expected is ServiceException:
            assert failure.value.context["public_message"] == "公开说明"
        else:
            assert "public_message" not in failure.value.context


def test_projection_omits_only_long_authorized_paths(catalog, project):
    data = {"items": [{"remark": "长" * 257, "mobile": "9" * 300}] * 2 + [{"remark": "好" * 256}]}
    result = project(data, catalog.details[USER], ["items[].remark"], 4096, TARGET)
    assert result.omitted == ("items[].remark",)
    assert result.truncated and result.data["items"] == [{}, {}, {"remark": "好" * 256}]
    assert "mobile" not in result.model_dump_json()


def test_projection_uses_declared_time_and_enum_paths(catalog, project):
    row = catalog.details["GET /admin-api/member/user/page"]
    fields = [
        "items[].createTime",
        "items[].loginDate",
        "items[].birthday",
        "items[].registerTerminal",
    ]
    data = {
        "items": [
            {
                "createTime": "2026-12-23T08:52:05",
                "loginDate": "2026-12-23T09:52:05+01:00",
                "birthday": "1998-05-20",
                "registerTerminal": 40,
                "status": 1,
            },
            {"registerTerminal": 999},
        ]
    }
    projected = project(data, row, fields, 4096, TARGET).data["items"]
    assert projected == [
        {
            "createTime": "2026-12-23 16:52:05",
            "loginDate": "2026-12-23 16:52:05",
            "birthday": "1998-05-20",
            "registerTerminal": 40,
            "registerTerminalText": "桌面端",
        },
        {"registerTerminal": 999},
    ]


def test_recommended_integer_fields_are_explained(catalog):
    ordinary = set(
        """amountFen approvalRuleVersion areaId attemptCount attemptNo attempts authorizationRevision
        availableStock checkCount costPriceFen currentStep day discountPercent experience level marketPriceFen
        maxPriceFen minPriceFen paidSeq point priceFen remainingPoint reservedStock ruleVersion seqNo size
        skuCount sort stepNo stock thresholdFen total totalExperience totalPoint totalStock userCount
        userExperience version quantity unitPriceFen orderVersion refundVersion payVersion payRefundVersion""".split()
    )
    unknown = []
    for key, row in catalog.details.items():
        if row.advice != "recommended":
            continue
        route = catalog.endpoints[key]
        schema = route.response_model.model_json_schema(
            mode="serialization", by_alias=route.response_model_by_alias
        )
        for path, node in ResultUtils.fields(route, schema, row.sensitive_fields).items():
            if (key, path) == ("GET /admin-api/system/notification/message/get-unread-count", "$"):
                continue
            if (
                node.get("type") == "integer"
                and path.split(".")[-1] not in ordinary
                and path not in row.value_keys
            ):
                unknown.append((key, path))
    assert not unknown


@pytest.mark.parametrize(
    "route,field,code,english",
    [
        ("member/user/page", "registerTerminal", 40, "Desktop"),
        ("member/experience-record/page", "bizType", 0, "Admin adjustment"),
        ("member/point/record/page", "bizType", 1, "Check-in"),
        ("system/notification/page", "builtin", 1, "Built-in"),
        ("system/permission/role/page", "dataScope", 5, "Own data only"),
        ("system/notification/message/page", "noticeType", 1, "System"),
    ],
)
def test_english_code_labels_follow_the_projection(
    catalog, values, project, route, field, code, english
):
    values.locale = "en-US"
    row = catalog.details["GET /admin-api/" + route]
    fields = ["items[]." + field]
    result = project({"items": [{field: code, "id": "12"}]}, row, fields, 4096, TARGET)
    assert result.data == {"items": [{field: code, field + "Text": english}]}
    with pytest.raises(AiException) as exc:
        project(
            {"items": [{field: code}]},
            row,
            fields,
            len(result.model_dump_json().encode()) - 1,
            TARGET,
        )
    assert exc.value.error_code == AiErrorCodes.RESULT_TOO_LARGE


def test_detail_full_text_only_within_budget(catalog, project):
    entry = catalog.details["GET /admin-api/system/announcement/get"]
    data = {"id": "1", "content": "正文" * 500, "title": "通知"}
    fields = ["id", "title", "content"]
    result = project(data, entry, fields, 4096, TARGET)
    assert result.data == data and result.omitted == () and not result.truncated
    limit = len(result.model_dump_json().encode())
    assert project(data, entry, fields, limit, TARGET) == result
    cut = project(data, entry, fields, limit - 1, TARGET)
    assert (
        cut.omitted == ("content",) and cut.truncated and cut.data == {"id": "1", "title": "通知"}
    )
    page = catalog.details["GET /admin-api/system/announcement/page"]
    assert project({"items": [data]}, page, ["items[].content"], 4096, TARGET).omitted == (
        "items[].content",
    )


def test_partial_lists_report_paths(catalog, project):
    row = catalog.details["GET /admin-api/product/spu/get"]
    data = {"skus": [{"id": str(i), "specs": [{"valueId": "9"}] * 21} for i in range(21)]}
    result = project(data, row, list(row.initial_fields), 65000, TARGET)
    assert len(result.data["skus"]) == 20 and result.truncated
    assert result.omitted == ("skus", "skus[].specs")
    page = catalog.details[USER]
    assert project(
        {"items": [{"id": str(i)} for i in range(21)]}, page, ["items[].id"], 4096, TARGET
    ).omitted == ("items",)
    assert project([{"id": "7"}] * 21, row, ["[].id"], 4096, TARGET).omitted == ("$",)


def test_null_omitting_response_restores_only_authorized_values(catalog, project):
    original = catalog.details["GET /admin-api/product/brand/page"]
    row = original.model_copy(update={"exclude_none": True})
    source = {"items": [{"id": "1"}]}
    fields = ["items[].id", "items[].logoUrl"]
    assert project(source, row, fields, 4096, TARGET).data == {
        "items": [{"id": "1", "logoUrl": None}]
    }
    assert project(source, original, fields, 4096, TARGET).data == source
    assert project(source, row, ["items[].id"], 4096, TARGET).data == source


def test_paid_order_and_message_time_are_local(catalog, project):
    for path, field in (
        ("trade/order/get", "paidAt"),
        ("im/message/send-result", "createTime"),
        ("im/service/message/send-result", "createTime"),
    ):
        row = catalog.details["GET /admin-api/" + path]
        assert (
            project({field: "2026-12-23T08:55:00"}, row, [field], 4096, TARGET).data[field]
            == "2026-12-23 16:55:00"
        )


@pytest.mark.parametrize("resource", ["order", "refund"])
def test_trade_time_range_uses_local_calendar_days(catalog, values, resource):
    key = f"GET /admin-api/trade/{resource}/page"
    args = catalog.arguments[key]
    spec = catalog.spec(catalog.details[key])
    query = {"page": 1, "pageSize": 10, "createTime": ["2026-12-23", "2026-12-23"]}
    normalized = args.normalize(spec, args.utc_arguments({"query": query}, values.dates))
    assert normalized.query["createTime"] == ["2026-12-22T16:00:00", "2026-12-23T15:59:59"]
    assert args.normalize(spec, {"query": normalized.query}) == normalized


@pytest.mark.parametrize(
    "resource,path,field",
    [
        ("im/message/list", "items[].createTime", "createTime"),
        ("im/service/message/list", "items[].createdAt", "createdAt"),
        ("infra/server/list", "py.startTime", "startTime"),
    ],
)
def test_message_history_and_process_start_are_local(catalog, project, resource, path, field):
    row = catalog.details["GET /admin-api/" + resource]
    source = (
        {"py": {field: "2026-12-22T16:30:00+00:00"}}
        if field == "startTime"
        else {"items": [{field: "2026-12-22T16:30:00"}]}
    )
    data = project(source, row, [path], 4096, TARGET).data
    record = data["py"] if field == "startTime" else data["items"][0]
    assert record[field] == "2026-12-23 00:30:00"


@pytest.mark.parametrize("nested", [False, True])
def test_segment_omits_only_nonempty_recursive_groups(catalog, project, nested):
    route = catalog.details["GET /admin-api/member/segment/get"]
    groups = (
        [{"conditions": [{"field": "point", "operator": "gte", "value": 300}]}] if nested else []
    )
    rule = {
        "conditions": [{"field": "nickname", "operator": "is_not_null", "value": "private"}],
        "groups": groups,
    }
    data = {"id": "7", "description": "未勾选", "ruleExpression": rule}
    assert "description" in route.selectable_fields
    fields = [field for field in route.initial_fields if field != "description"]
    result = project(data, route, fields, 4096, TARGET)
    assert result.omitted == (("ruleExpression.groups",) if nested else ())
    assert not result.truncated
    assert result.data == {
        "id": "7",
        "ruleExpression": {"conditions": [{"field": "nickname", "operator": "is_not_null"}]},
    }


def test_complete_operate_log_page_omits_unstructured_user_info(catalog, project):
    route = catalog.details["GET /admin-api/system/logger/operate-log/page"]
    items = [
        {"id": key, "userInfo": {"nickname": "渡山客服"}, "operatorName": "渡山客服"}
        for key in ("1", "2")
    ]
    result = project({"items": items, "total": 2}, route, route.initial_fields, 4096, TARGET)
    assert result.returned == 2
    assert result.omitted == ("items[].userInfo",)
    assert result.truncated is False
    assert [row["operatorName"] for row in result.data["items"]] == ["渡山客服", "渡山客服"]


def test_totals_by_status_use_translated_and_raw_values(catalog, project):
    data = {
        "total": 7,
        "items": [{"status": s, "amountFen": n} for s, n in [(1, 200000), (99, 100), (1, 24000)]],
    }
    out = project(
        data, catalog.details[USER], ["items[].status", "items[].amountFen", "total"], 4096, TARGET
    )
    assert out.data["totals"] == {
        "count": 3,
        "amountYuan": "2241.00",
        "partial": True,
        "byStatus": [
            {"status": "开启", "count": 2, "amountYuan": "2240.00"},
            {"status": 99, "count": 1, "amountYuan": "1.00"},
        ],
    }


def test_totals_recomputed_after_size_trim(catalog, project):
    rows = [{"amountFen": 100}, {"amountFen": 200}, {"amountFen": 900}]
    row = catalog.details[USER]
    fields = ["items[].amountFen", "total"]
    data = {"total": 3, "items": rows}
    budget = len(project(data, row, fields, 4096, TARGET).model_dump_json().encode()) - 1
    out = project(data, row, fields, budget, TARGET)
    assert len(out.model_dump_json().encode()) <= budget
    assert out.returned == 2 and out.omitted == ("items",) and out.truncated
    assert out.data["totals"] == {"amountYuan": "3.00", "count": 2, "partial": True}


def test_totals_multiple_fields_in_top_level_rows(catalog, project):
    rows = [{"priceFen": 5, "feeFen": 300, "sub": {"priceFen": 10}}] * 2
    out = project(
        rows, catalog.details[USER], ["[].priceFen", "[].feeFen", "[].sub.priceFen"], 4096, TARGET
    )
    assert out.data["totals"] == {"count": 2, "priceYuan": "0.10", "feeYuan": "6.00"}
    assert out.returned == len(out.data["items"]) == 2 and not out.omitted


def test_totals_only_authorized_amounts(catalog, project):
    route = catalog.details["GET /admin-api/product/spu/page"]
    assert {"items[].minPriceFen", "items[].maxPriceFen"} <= set(route.selectable_fields)
    data = {"items": [{"minPriceFen": 10, "maxPriceFen": 200}] * 2}
    out = project(data, route, ["items[].minPriceFen"], 4096, TARGET)
    assert out.data["totals"] == {"minPriceYuan": "0.20", "count": 2}
    assert "maxPrice" not in out.model_dump_json()


def test_totals_negative_and_zero(catalog, project):
    data = [{"deltaFen": v} for v in [-206, 5, 0]]
    out = project(data, catalog.details[USER], ["[].deltaFen"], 4096, TARGET)
    assert out.data["totals"] == {"deltaYuan": "-2.01", "count": 3}


@pytest.mark.parametrize("items", [[{"amountFen": 1}], [{"id": "1"}, {"id": "2"}]])
def test_no_totals_for_single_row_or_no_amount(catalog, project, items):
    out = project(
        {"items": items}, catalog.details[USER], ["items[].id", "items[].amountFen"], 4096, TARGET
    )
    assert "totals" not in out.data


def test_payment_page_groups_paid_amount_separately(catalog, project):
    samples = Path(__file__).resolve().parents[2] / "module_pay/contracts/admin.json"
    path = "/admin-api/pay/order/page"
    example = next(x for x in json.loads(samples.read_text("utf-8")) if x["path"] == path)
    paid = example["response"]["data"]["items"][0]
    assert paid["state"] == "PAID"
    items = [
        dict(paid, id=str(i), bizNo=f"{i:032X}", amountFen=fen)
        for i, fen in enumerate([12900, 19900, 29900, 39900, 49900, 59900, 11700], 1)
    ]
    items.append(
        dict(
            paid, id="8", bizNo=f"{8:032X}", state="OPEN", amountFen=9900, paidSeq=None, paidAt=None
        )
    )
    key = "GET " + path
    model = catalog.endpoints[key].response_model
    page = model.model_validate({"code": 0, "data": {"items": items, "total": 8}})
    route = catalog.details[key]
    result = project(
        page.data.model_dump(mode="json", by_alias=True),
        route,
        list(route.initial_fields),
        32768,
        TARGET,
    )
    assert result.data["totals"] == {
        "count": 8,
        "amountYuan": "2340.00",
        "byStatus": [
            {"status": "PAID", "count": 7, "amountYuan": "2241.00"},
            {"status": "OPEN", "count": 1, "amountYuan": "99.00"},
        ],
    }


def test_totals_prefer_status_and_use_state_text(catalog, project):
    items = [
        {"state": "OPEN", "stateText": "待支付", "amountFen": 110},
        {"state": "OPEN", "stateText": "待支付", "status": 1, "amountFen": 200},
    ]
    fields = ["items[].state", "items[].stateText", "items[].status", "items[].amountFen"]
    out = project({"items": items}, catalog.details[USER], fields, 4096, TARGET)
    assert out.data["totals"]["byStatus"] == [
        {"status": "待支付", "count": 1, "amountYuan": "1.10"},
        {"status": "开启", "count": 1, "amountYuan": "2.00"},
    ]


def test_wrapped_amount_rows_keep_partial_list_and_record_paths(catalog, project):
    rows = [{"amountFen": 100, "postIds": ["1"] * 21}] * 21
    result = project(rows, catalog.details[USER], ["[].amountFen", "[].postIds[]"], 32768, TARGET)
    assert result.omitted == ("$", "items[].postIds")
    assert result.truncated and result.returned == 20
    assert result.data["totals"] == {"partial": True, "amountYuan": "20.00", "count": 20}
