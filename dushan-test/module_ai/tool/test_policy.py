from contextlib import nullcontext
from dataclasses import replace
from types import SimpleNamespace
from unittest.mock import AsyncMock

import pytest
from pydantic import ValidationError

from fixtures.config_factory import ConfigFactory
from framework.common.dates.date_utils import DateUtils
from framework.common.dates.datetime_options import DateTimeOptions
from framework.common.exception import GlobalErrorCodeConstants, ServiceException
from framework.starter_ai.public import Claim, ToolCall
from framework.starter_database.dialects.kingbase_asyncpg_dialect import KingbaseAsyncpgDialect
from framework.starter_di.public import ApplicationContext
from framework.starter_security.public import (
    SecurityErrorCodes,
    SecurityException,
    SecuritySettings,
)
from framework.starter_web.public import RoutePolicy
from module_ai.controller.admin.tool.vo.grant_req_vo import GrantReqVO
from module_ai.controller.admin.tool.vo.policy_update_req_vo import PolicyUpdateReqVO
from module_ai.definitions.constants.error_code_constants import ErrorCodeConstants as Errors
from module_ai.framework.tool.catalog_resource import CatalogResource
from module_ai.framework.tool.route_catalog import RouteCatalog
from module_ai.service.chat.chat_service_impl import ChatServiceImpl
from module_ai.service.tool.tool_service_impl import ToolServiceImpl

POST = "GET /admin-api/system/dept/post/page"
WRITE = "PUT /admin-api/product/brand/update"
PUBLIC = "GET /admin-api/system/auth/registration-enabled"
WARNING = "POST /admin-api/system/permission/assign-user-role"
ANOTHER = "POST /admin-api/system/permission/assign-role-menu"


def grant(catalog, key):
    row = catalog.details[key]
    return GrantReqVO(
        route_key=key, definition_hash=row.definition_hash, result_fields=list(row.initial_fields)
    )


@pytest.fixture
def service(catalog, monkeypatch):
    settings = {SecuritySettings: SimpleNamespace(bizlog_enabled=False)}
    monkeypatch.setattr(ApplicationContext, "lookup", settings.__getitem__)
    tools = ToolServiceImpl()
    tools.dates = DateUtils(
        ConfigFactory.build(DateTimeOptions, "datetime", timezone="Asia/Shanghai")
    )
    tools._catalog = lambda: catalog
    limits = SimpleNamespace(mode="read_only", enabled=True, tool_limit=2, result_bytes=1024)
    grants = [grant(catalog, k) for k in (POST, WRITE, PUBLIC)]
    row = SimpleNamespace(
        version=7, grants_json=tools._grants.dump_json(grants, by_alias=True).decode()
    )
    tools.policies = SimpleNamespace(select_admin=AsyncMock(return_value=row))
    tools.models = SimpleNamespace(load_limits=AsyncMock(return_value=limits))
    tools.security = SimpleNamespace(
        allowed_policies=AsyncMock(return_value={POST, WRITE, "confirm"})
    )
    return tools


async def test_search_more_excludes_writes_in_read_only_mode(service, catalog):
    turn_limits = SimpleNamespace(mode="read_write", tool_limit=1)
    write_name = catalog.details[WRITE].summary
    result = await service.search("/admin-api/", turn_limits)
    assert result.total == 2 and len(result.more) == 1
    assert write_name not in result.more
    service.models.load_limits.return_value.mode = "read_write"
    result = await service.search("/admin-api/", turn_limits)
    assert result.total == 3 and write_name in result.more
    turn_limits.mode = "read_only"
    result = await service.search("/admin-api/", turn_limits)
    assert result.total == 2 and write_name not in result.more


async def test_intersection_is_live(service, catalog):
    modules = await service.module_counts()
    assert {m.module: m.count for m in modules} == {"system": 2}
    limits = service.models.load_limits.return_value
    assert not (await service.search("brand", limits)).specs
    limits.mode = "read_write"
    assert (await service.search("brand", limits)).specs[0].route_key == WRITE
    service.security.allowed_policies.return_value = {WRITE}
    assert not (await service.search("brand", limits)).specs
    assert not (await service.search("岗位", limits)).specs
    assert (await service.search("registration-enabled", limits)).specs[0].route_key == PUBLIC
    policies = service.security.allowed_policies.call_args.args[0]
    assert PUBLIC not in policies and policies[WRITE] is catalog.policies[WRITE]
    assert policies[WRITE].permission_mode == "all" and len(policies[WRITE].permissions) == 2
    assert policies["confirm"].permissions == ("ai:chat:confirm",)
    limits.enabled = False
    with pytest.raises(ServiceException) as exc:
        await service.module_counts()
    assert exc.value.error_code == Errors.AI_DISABLED


async def test_old_grant_expires_when_live_policy_changes(service, catalog, monkeypatch):
    route = catalog.endpoints[POST]
    old = catalog.spec(catalog.details[POST])
    changed = replace(catalog.policies[POST], scope_mode="any", scopes=("local",))
    monkeypatch.setattr(route.endpoint, RoutePolicy.ATTRIBUTE, changed)
    new = RouteCatalog(type(catalog.routes)([route]), CatalogResource().load(), catalog.i18n)
    assert new.details[POST].definition_hash != old.definition_hash
    service._catalog = lambda: new
    assert not (await service.search("岗位", service.models.load_limits.return_value)).specs
    with pytest.raises(ServiceException) as exc:
        await service.prepare(old, ToolCall(call_id="c", name="t1_1", arguments={}))
    assert exc.value.error_code == Errors.CATALOG_CHANGED


async def test_recheck_before_execution(service, catalog):
    spec = catalog.spec(catalog.details[POST])
    command = await service.prepare(
        spec, ToolCall(call_id="a", name="t1_1", arguments={"query": {"page": 1, "pageSize": 1}})
    )
    await service.revalidate(command)
    with pytest.raises(ServiceException) as error:
        await service.execute_claimed(Claim(action_id=1), command)
    assert error.value.error_code == Errors.ACTION_MISMATCH
    service.security.allowed_policies.return_value = set()
    with pytest.raises(SecurityException) as denied:
        await service.execute_read(command)
    assert denied.value.error_code == SecurityErrorCodes.DENIED
    service.security.allowed_policies.return_value = {POST}
    command.normalized.query["page"] = 2
    with pytest.raises(ServiceException) as changed:
        await service.execute_read(command)
    assert changed.value.error_code == Errors.ACTION_MISMATCH
    service.policies.select_admin.return_value.version += 1
    with pytest.raises(ServiceException) as stale:
        await service.execute_read(command)
    assert stale.value.error_code == Errors.CATALOG_CHANGED


async def test_cannot_use_read_path_for_write(service, catalog):
    service.models.load_limits.return_value.mode = "read_write"
    cmd = await service.prepare(
        catalog.spec(catalog.details[WRITE]),
        ToolCall(
            call_id="c",
            name="t1_1",
            arguments={
                "body": {
                    "name": "编辑",
                    "id": "9",
                    "version": 1,
                    "logoUrl": None,
                    "sort": 0,
                    "status": 1,
                }
            },
        ),
    )
    with pytest.raises(ServiceException) as read:
        await service.execute_read(cmd)
    assert read.value.error_code == Errors.READ_ONLY
    with pytest.raises(ServiceException) as fake:
        await service.execute_claimed({"action_id": 2}, cmd)
    assert fake.value.error_code == Errors.ACTION_MISMATCH
    forged = cmd.model_copy(update={"spec": cmd.spec.model_copy(update={"effect": "read"})})
    with pytest.raises(ServiceException) as denied:
        await service.execute_read(forged)
    assert denied.value.error_code == Errors.ACTION_MISMATCH


async def test_update_recomputes_full_set(service, catalog):
    req = PolicyUpdateReqVO(
        version=7,
        catalog_hash=catalog.catalog_hash,
        grants=[grant(catalog, WARNING), grant(catalog, ANOTHER)],
        acknowledged=[WARNING, ANOTHER],
    )
    for missing in PolicyUpdateReqVO.model_fields:
        with pytest.raises(ValidationError):
            PolicyUpdateReqVO.model_validate(req.model_dump(by_alias=False, exclude={missing}))
    for acknowledged in ([ANOTHER], [WARNING], [POST, ANOTHER], [WARNING, WARNING, ANOTHER], []):
        with pytest.raises(ServiceException) as exc:
            await service.update(req.model_copy(update={"acknowledged": acknowledged}))
        assert exc.value.error_code == Errors.ACK_REQUIRED
    user = grant(catalog, "GET /admin-api/system/user/page")
    for fields in (["items[].email"], ["items"], ["*"], ["items[].id", "items[].id"]):
        with pytest.raises(ServiceException) as exc:
            await service.update(
                req.model_copy(
                    update={"grants": [user.model_copy(update={"result_fields": fields})]}
                )
            )
        assert exc.value.error_code == GlobalErrorCodeConstants.VALIDATION_ERROR
    with pytest.raises(ServiceException) as exc:
        await service.update(req.model_copy(update={"grants": [user, user]}))
    assert exc.value.error_code == GlobalErrorCodeConstants.VALIDATION_ERROR
    with pytest.raises(ValidationError):
        GrantReqVO(route_key=POST, definition_hash="a" * 64, result_fields=[])


@pytest.mark.parametrize(
    "dialect,expression",
    [
        ("mysql", "utc_timestamp()"),
        ("oceanbase", "utc_timestamp()"),
        ("postgresql", "timezone('UTC', clock_timestamp())"),
        ("opengauss", "timezone('UTC', clock_timestamp())"),
        (KingbaseAsyncpgDialect.name, "timezone('UTC', clock_timestamp())"),
        ("dm", "sys_extract_utc(CURRENT_TIMESTAMP)"),
    ],
)
async def test_claim_checks_expiry_with_session_clock(service, catalog, dialect, expression):
    service.chat = ChatServiceImpl()
    session = SimpleNamespace(sync_session=SimpleNamespace(dialect_name=dialect))
    service.database = SimpleNamespace(read_session=lambda *, force_primary: nullcontext(session))
    service.invoker = SimpleNamespace(
        employee=lambda: SimpleNamespace(account_id="12", family_id="f")
    )
    read = AsyncMock(return_value=SimpleNamespace(scalar_one_or_none=lambda: 7))
    service.actions = SimpleNamespace(read_from_primary=read)
    call = SimpleNamespace(
        spec=catalog.spec(catalog.details[WRITE]), policy_version=1, argument_hash="a" * 64
    )
    await service._check_claim(Claim(7), call)
    sql = str(read.await_args.args[0].compile(compile_kwargs={"literal_binds": True}))
    assert "execute_until > " + expression in sql


def timed_service(service, catalog, key, timezone):
    service.dates = DateUtils(ConfigFactory.build(DateTimeOptions, "datetime", timezone=timezone))
    service._available = AsyncMock(return_value=(None, 7, {key: grant(catalog, key)}))
    return catalog.spec(catalog.details[key])


@pytest.mark.parametrize(
    "zone,day,start,end",
    [
        ("Asia/Shanghai", "2026-12-23", "2026-12-22T16:00:00", "2026-12-23T15:59:59"),
        ("UTC", "2026-12-23", "2026-12-23T00:00:00", "2026-12-23T23:59:59"),
        ("America/New_York", "2026-03-08", "2026-03-08T05:00:00", "2026-03-09T03:59:59"),
        ("America/New_York", "2026-11-01", "2026-11-01T04:00:00", "2026-11-02T04:59:59"),
    ],
)
async def test_local_interval_prepared_once(service, catalog, zone, day, start, end):
    key = "GET /admin-api/member/user/page"
    spec = timed_service(service, catalog, key, zone)
    query = {"page": 1, "pageSize": 10, "createTime": [day, day]}
    call = await service.prepare(
        spec, ToolCall(call_id="a", name="t1_1", arguments={"query": query})
    )
    assert call.normalized.query["createTime"] == [start, end]
    assert (await service._check(catalog, call))[2] == call.normalized
    if zone == "Asia/Shanghai":
        assert [
            ts for ts in ["2026-12-22T15:30:00", "2026-12-22T16:30:00"] if start <= ts <= end
        ] == ["2026-12-22T16:30:00"]


@pytest.mark.parametrize("stamp", ["2026-12-23", "2026-03-08 02:30:00", "2026-11-01 01:30:00"])
async def test_invalid_local_time_requires_correction(service, catalog, stamp):
    spec = timed_service(
        service, catalog, "PUT /admin-api/system/announcement/update", "America/New_York"
    )
    body = {
        "id": "12",
        "title": "公告",
        "content": "内容",
        "status": 0,
        "publisher": "渡山助理",
        "category": 1,
        "publishTime": stamp,
    }
    with pytest.raises(ServiceException) as exc:
        await service.prepare(spec, ToolCall(call_id="a", name="t1_1", arguments={"body": body}))
    assert exc.value.field_errors[0].field == "body.publishTime"


async def test_explicit_offset_and_nested_time(service, catalog):
    spec = timed_service(
        service, catalog, "PUT /admin-api/system/announcement/update", "America/New_York"
    )
    body = {
        "id": "12",
        "title": "公告",
        "content": "内容",
        "status": 0,
        "publisher": "渡山助理",
        "category": 1,
        "publishTime": "2026-11-01T01:30:00-04:00",
    }
    prepared = await service.prepare(
        spec, ToolCall(call_id="a", name="t1_1", arguments={"body": body})
    )
    assert prepared.normalized.body["publishTime"] == "2026-11-01T05:30:00"
    assert (await service._check(catalog, prepared))[2] == prepared.normalized
    key = "PUT /admin-api/infra/codegen/update"
    converted = catalog.arguments[key].utc_arguments(
        {"body": {"table": {"createTime": "2026-12-23 12:05:00"}}}, service.dates
    )
    assert converted["body"]["table"]["createTime"] == "2026-12-23T17:05:00"


@pytest.mark.parametrize(
    "key,body,name",
    [
        (
            "POST /admin-api/pay/refund/create",
            dict(orderId="12", amountFen=100, reasonCode="ORDER_ERROR", version=1),
            "bizRefundNo",
        ),
        (
            "POST /admin-api/pay/demo-order/create",
            dict(memberId="3", title="测试订单", amountFen=1),
            "requestKey",
        ),
        (
            "POST /admin-api/pay/demo-order/refund",
            dict(id="3", version=1, orderVersion=1, reasonCode="ORDER_ERROR"),
            "bizRefundNo",
        ),
        (
            "POST /admin-api/im/service/message/send",
            dict(conversationId="7", text="hello", expectedVersion=1, leaseVersion=2),
            "requestId",
        ),
        (
            "POST /admin-api/im/service/transfer",
            dict(conversationId="7", targetAgentId="3", expectedVersion=1, leaseVersion=2),
            "requestId",
        ),
        *[
            (
                f"POST /admin-api/im/service/{action}",
                dict(conversationId="7", expectedVersion=1, leaseVersion=2),
                "requestId",
            )
            for action in ("claim", "end")
        ],
        ("POST /admin-api/im/message/send", dict(conversationId="7", text="hello"), "requestId"),
        ("PUT /admin-api/crm/receivable/settle", dict(id="12", ruleVersion=2), "requestId"),
        ("PUT /admin-api/member/user/update-point", dict(id="7", changePoint=50), "bizId"),
    ],
)
async def test_request_identifier_generated_once_and_never_accepted(
    service, catalog, key, body, name
):
    import base64
    import secrets
    from datetime import datetime
    from uuid import UUID

    from pydantic import SecretStr

    from module_ai.framework.chat.action_receipt_builder import ActionReceiptBuilder

    spec = timed_service(service, catalog, key, "UTC")
    arguments = {"body": body}
    if "query" in spec.input_schema["properties"]:
        arguments["query"] = {}
    request = ToolCall(call_id="a", name="t1_1", arguments=arguments)
    first = await service.prepare(spec, request)
    second = await service.prepare(spec, request)
    identifier = first.normalized.body[name]
    assert name not in request.arguments["body"]
    assert second.normalized.body[name] != identifier
    if name in ("requestId", "bizId"):
        assert UUID(identifier).version == 4 and str(UUID(identifier)) == identifier
    else:
        assert len(identifier) == 32 and identifier == bytes.fromhex(identifier).hex().upper()
    assert (await service._check(catalog, first))[2].body[name] == identifier
    assert (
        catalog.arguments[key].normalize(spec, {**arguments, "body": first.normalized.body})
        == first.normalized
    )
    builder = ActionReceiptBuilder()
    builder.dates = service.dates
    assert {f for _, f, *_ in builder._parameters(first)} == set(body)
    builder.settings = SimpleNamespace(
        master_keys={"test": SecretStr(base64.b64encode(secrets.token_bytes(32)).decode())}
    )
    row = SimpleNamespace(
        id=1,
        user_id=2,
        family_hash="f" * 64,
        message_id=3,
        args_kid="test",
        argument_hash=first.argument_hash,
        policy_version=first.policy_version,
        route_key=key,
        definition_hash=spec.definition_hash,
        expires_at=datetime(2030, 1, 1),
    )
    cipher, aad = builder.cipher(row)
    nonce = secrets.token_bytes(12)
    sealed = cipher.encrypt(nonce, first.model_dump_json(by_alias=False).encode(), aad)
    row.args_cipher = base64.b64encode(nonce + sealed).decode()
    for _ in range(3):
        assert (await service._check(catalog, builder.decode(row)))[2].body[name] == identifier
    forged = request.model_copy(
        update={"arguments": {**arguments, "body": dict(body, **{name: identifier})}}
    )
    with pytest.raises(ServiceException) as exc:
        await service.prepare(spec, forged)
    assert exc.value.field_errors[0].message_key == "validation.extra_field"
    assert identifier not in str(exc.value.field_errors)


async def test_direct_settlement_does_not_submit_for_approval(service, catalog):
    key = "PUT /admin-api/crm/receivable/settle"
    spec = timed_service(service, catalog, key, "UTC")
    first = await service.prepare(
        spec, ToolCall(call_id="a", name="t1_1", arguments={"body": {"id": "12"}})
    )
    assert first.normalized.body == {"id": "12"}
    assert (await service._check(catalog, first))[2] == first.normalized


def test_all_literal_log_business_numbers_are_decimal():
    import ast
    from pathlib import Path

    root = Path(__file__).resolve().parents[3] / "dushan-backend"
    bad = []
    for folder in [root / "framework", *root.glob("module_*"), root / "server"]:
        for path in folder.rglob("*.py"):
            source = path.read_text(encoding="utf-8")
            if "LogRecordSpec" not in source:
                continue
            for node in ast.walk(ast.parse(source)):
                if (
                    not isinstance(node, ast.Call)
                    or ast.unparse(node.func).split(".")[-1] != "LogRecordSpec"
                ):
                    continue
                values = node.args[3:4] + [
                    arg.value for arg in node.keywords if arg.arg == "biz_no"
                ]
                for arg in values:
                    if isinstance(arg, ast.Constant):
                        value = arg.value
                        if not isinstance(value, str) or (
                            "{{" not in value and not (value.isascii() and value.isdecimal())
                        ):
                            bad.append((path.relative_to(root), node.lineno, value))
    assert not bad


def test_policy_change_summary_counts_and_limits_each_list():
    from module_ai.service.tool.tool_service_impl import ToolServiceImpl

    def grants(prefix):
        return [
            GrantReqVO(route_key=f"{prefix}{i}", definition_hash="b" * 64, result_fields=["name"])
            for i in range(21)
        ]

    old = grants("old")
    new = grants("new")
    same = GrantReqVO(route_key="same", definition_hash="a" * 64, result_fields=["id", "name"])
    rows = {
        g.route_key: SimpleNamespace(summary=g.route_key, effect="write" if g == new[0] else "read")
        for g in [*old, *new, same]
    }
    desc = ToolServiceImpl._policy_changes(
        rows, [*old, same], [*new, same.model_copy(update={"result_fields": ["name"]})]
    )
    assert "共开放 22 个接口" in desc and "写接口 1 个" in desc and "返回字段调整 1 个" in desc
    assert "新增" in desc and "取消" in desc and desc.count("等 21 个") == 2
    assert all(x in desc for x in ("old19", "new19")) and all(
        x not in desc for x in ("old20", "new20")
    )
    reordered = same.model_copy(update={"result_fields": ["name", "id"]})
    assert "没有变化" in ToolServiceImpl._policy_changes(rows, [same], [reordered])


async def test_unexpected_body_on_a_write_without_body_is_a_field_error(service, catalog):
    key = "DELETE /admin-api/system/user/delete"
    spec = timed_service(service, catalog, key, "UTC")
    assert "body" not in spec.input_schema["properties"]
    with pytest.raises(ServiceException) as error:
        await service.prepare(
            spec, ToolCall(call_id="a", name="t1_1", arguments={"query": {"id": "5"}, "body": {}})
        )
    assert any(field.message_key == "validation.extra_field" for field in error.value.field_errors)
