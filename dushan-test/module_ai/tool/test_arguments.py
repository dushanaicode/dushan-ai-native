import pytest
from fastapi import APIRouter
from pydantic import BaseModel, ConfigDict

from framework.common.contracts import SnowflakeIdInput
from framework.common.exception import GlobalErrorCodeConstants, ServiceException
from framework.starter_ai.public import ToolSpec
from module_ai.util.tool.argument_utils import ArgumentUtils

BRAND = "PUT /admin-api/product/brand/update"
USERS = "GET /admin-api/system/user/page"
ASSIGN = "POST /admin-api/system/permission/assign-role-menu"
ID = "9223372036854775807"


def normalize(catalog, key, values):
    return catalog.arguments[key].normalize(catalog.spec(catalog.details[key]), values)


def test_contract_hash_and_null(catalog):
    values = {
        "body": {
            "name": "青石",
            "id": "83001",
            "version": 3,
            "logoUrl": None,
            "sort": 8,
            "status": 1,
        }
    }
    result = normalize(catalog, BRAND, values)
    actual = result.model_dump(by_alias=True)
    actual["definitionHash"] = "a" * 64
    assert (
        ArgumentUtils.digest(actual)
        == "09e9d25769a875895ff5f847f4561d196033de8878ed9fb1a7fd5ed3a8030a4e"
    )
    assert result.body == values["body"]
    assert result.path == result.query == {}
    del values["body"]["logoUrl"]
    with pytest.raises(ServiceException) as error:
        normalize(catalog, BRAND, values)
    assert error.value.field_errors[0].field == "body.logoUrl"
    assert error.value.field_errors[0].message_key == "validation.required"


def test_query_keeps_explicit_time_range_excluded_from_vo_output(catalog):
    page = {"page": 1, "pageSize": 10}
    span = ["2025-01-01T08:00:00+08:00", "2025-01-02T00:00:00Z"]
    call = normalize(catalog, USERS, {"query": {**page, "createTime": span}})
    assert call.query == {**page, "createTime": ["2025-01-01T00:00:00", "2025-01-02T00:00:00"]}
    assert normalize(catalog, USERS, {"query": call.query}) == call
    assert normalize(catalog, USERS, {"query": page}).query == page


def test_snowflake_array_and_set(catalog):
    req = {"roleId": ID, "authorizationRevision": 0, "menuIds": ["9", "3"]}
    command = normalize(catalog, ASSIGN, {"body": req})
    assert command.body == {**req, "menuIds": ["3", "9"]}
    req["menuIds"] = []
    assert normalize(catalog, ASSIGN, {"body": req}).body["menuIds"] == []
    query = {"ids": [ID, "3", "4"]}
    assert (
        normalize(catalog, "GET /admin-api/system/user/simple-list-by-ids", {"query": query}).query
        == query
    )
    assert normalize(
        catalog, USERS, {"query": {"page": 1, "pageSize": 20, "status": 0, "deptId": ID}}
    ).query == {"page": 1, "pageSize": 20, "status": 0, "deptId": ID}


@pytest.mark.parametrize(
    "value,field",
    [
        ({"page": 1}, "query.pageSize"),
        ({"pageSize": 10}, "query.page"),
        ({"page": False, "pageSize": 1}, "query.page"),
        ({"page": 1, "pageSize": 21}, "query.pageSize"),
        ({"page": 1, "pageSize": None}, "query.pageSize"),
        ({"page": 1, "pageSize": 1, "deptId": 123}, "query.deptId"),
        ({"page": 1, "pageSize": 1, "deptId": "03"}, "query.deptId"),
        ({"page": 1, "pageSize": 1, "mobile": None}, "query.mobile"),
        ({"page": 1, "pageSize": 1, "createTime": None}, "query.createTime"),
        ({"page": 1, "pageSize": 1, "page_size": 2}, "query"),
        ({"page": 1, "pageSize": 1, "password": "never-echo"}, "query"),
    ],
)
def test_validation_returns_only_path_and_constraint(catalog, value, field):
    with pytest.raises(ServiceException) as caught:
        normalize(catalog, USERS, {"query": value})
    exc = caught.value
    assert exc.error_code == GlobalErrorCodeConstants.VALIDATION_ERROR
    assert len(exc.field_errors) == 1 and exc.field_errors[0].field == field
    assert exc.field_errors[0].message_key.startswith("validation.")
    assert "never-echo" not in str(exc) + str(exc.field_errors)


class Item(BaseModel):
    model_config = ConfigDict(extra="forbid")
    id: SnowflakeIdInput
    label: str | None = None
    active: bool
    numbers: list[int]


class Payload(BaseModel):
    items: list[Item]


@pytest.fixture
def binding():
    router = APIRouter()

    @router.put("/sample/{slug}")
    def change(slug: str, body: Payload):
        raise AssertionError

    args = ArgumentUtils(router.routes[0])
    spec = ToolSpec(
        route_key="PUT /sample/{slug}",
        definition_hash="b" * 64,
        summary="编辑",
        effect="write",
        input_schema=args.schema,
    )
    return args, spec


def test_nested_explicit_fields(binding):
    args, spec = binding
    item = {"id": ID, "active": False, "numbers": [0, 2, 1]}
    body = {"items": [item, {**item, "numbers": [], "label": None}]}
    call = args.normalize(spec, {"body": body, "path": {"slug": "valid-1"}})
    assert call.body == body
    assert call.body["items"][0]["active"] is False
    assert "label" not in call.body["items"][0]
    assert call.body["items"][1]["label"] is None


@pytest.mark.parametrize("slug", ["..", ".", "/", "a/b", "a\\b", "%2F", "a?b", "a#b", ""])
def test_path_segments(binding, slug):
    args, spec = binding
    with pytest.raises(ServiceException):
        args.normalize(spec, {"path": {"slug": slug}, "body": {"items": []}})


@pytest.mark.parametrize("extra", ["headers", "url", "cookies", "authorization", "body", "path"])
def test_no_transport_parameters(catalog, extra):
    with pytest.raises(ServiceException):
        normalize(
            catalog, USERS, {"query": {"page": 1, "pageSize": 10}, extra: {"value": "private"}}
        )


def test_trade_refund_review_preserves_discriminated_body(catalog):
    key = "POST /admin-api/trade/refund/review"
    arguments = catalog.arguments[key]
    spec = catalog.spec(catalog.details[key])
    body = dict(
        id="93001", orderVersion=3, refundVersion=1, decision="REJECT", reviewNote="请补凭证"
    )
    assert arguments.normalize(spec, {"body": body}).body == body
    with pytest.raises(ServiceException):
        arguments.normalize(spec, {"body": body | {"decision": "APPROVE"}})


def test_point_adjustment_uses_a_delta(catalog):
    key = "PUT /admin-api/member/user/update-point"
    body = {"id": "7", "changePoint": 100, "bizId": "adjust-01"}
    assert normalize(catalog, key, {"body": body}).body == body
    with pytest.raises(ServiceException):
        normalize(catalog, key, {"body": {"id": "7", "point": 100, "bizId": "adjust-01"}})


def test_announcement_validation_carries_public_key(catalog):
    key = "PUT /admin-api/system/announcement/update"
    body = dict(id="7", title="改名", content="不回显", status=2, publisher="渡山助理", category=1)
    with pytest.raises(ServiceException) as denied:
        normalize(catalog, key, {"body": body})
    (field,) = denied.value.field_errors
    assert field.field == "body.status"
    assert field.message_key == "validation.system.announcement_draft_only"
    assert "不回显" not in str(denied.value.field_errors)


def test_required_fields_and_bounds_reach_feedback_together(catalog):
    with pytest.raises(ServiceException) as denied:
        normalize(
            catalog,
            "POST /admin-api/crm/receivable/create",
            {"body": {"entryNo": "AR-1", "amountFen": 0}},
        )
    fields = {err.field: err for err in denied.value.field_errors}
    assert {name for name, err in fields.items() if err.message_key == "validation.required"} == {
        "body.customerId",
        "body.title",
        "body.dueDate",
    }
    assert fields["body.amountFen"].message_key == "validation.greater_than_equal"
    assert fields["body.amountFen"].format_args == ("1",)
    with pytest.raises(ServiceException) as many:
        normalize(catalog, BRAND, {"body": {"never_echo": "private"}})
    assert len(many.value.field_errors) == 5
    assert "never_echo" not in str(many.value.field_errors)


def test_change_point_keeps_sign_and_zero_instructions(catalog):
    prop = catalog.details["PUT /admin-api/member/user/update-point"].parameter_schema[
        "properties"
    ]["body"]["properties"]["changePoint"]
    assert prop["description"] == "变动积分，正数为增加，负数为减少，不能为 0"


def test_explicit_identifier_default_survives_tool_schema():
    class PayloadWithDefault(BaseModel):
        code: str = "PUBLIC-2026"
        page: int = 3

    router = APIRouter()

    @router.post("/sample")
    def create(body: PayloadWithDefault):
        raise AssertionError

    fields = ArgumentUtils(router.routes[0]).schema["properties"]["body"]["properties"]
    assert fields["code"]["default"] == "PUBLIC-2026"
    assert "default" not in fields["page"]
