import asyncio
import base64
import json
import os
import secrets
from contextlib import nullcontext
from datetime import datetime, timedelta
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import AsyncMock
from uuid import uuid4

import pytest
from sqlalchemy import func, select
from starlette.requests import HTTPConnection

from fixtures.config_factory import ConfigFactory
from fixtures.database_fixtures import owned_mysql_checkout, verified_lifespan
from fixtures.resource_ownership import owned_mysql_database
from framework.common.dates.date_utils import DateUtils
from framework.common.dates.datetime_options import DateTimeOptions
from framework.common.exception import GlobalErrorCodeConstants, ServiceException
from framework.common.page.config.page_settings import PageSettings
from framework.starter_ai.public import (
    AiErrorCodes,
    AiEvent,
    AiSettings,
    BaseProvider,
    Claim,
    Decision,
    FinishChunk,
    HistoryMessage,
    Limits,
    NormalizedCall,
    PreparedCall,
    PreviewSnapshot,
    ReadRecord,
    SearchResult,
    TextChunk,
    ToolCallingEngine,
    ToolDeltaChunk,
    ToolResult,
    ToolSpec,
    Turn,
    Usage,
)
from framework.starter_data_permission.core.data_permission_policy import DataPermissionPolicy
from framework.starter_data_permission.core.data_permission_registry import DataPermissionRegistry
from framework.starter_data_permission.model.data_grant import DataGrant
from framework.starter_database.exception.transaction_outcome import TransactionOutcome
from framework.starter_database.pagination.sql_paginator import SqlPaginator
from framework.starter_database.public import DatabaseException, DatabaseSettings, SessionProvider
from framework.starter_security.public import SecurityRealm
from framework.starter_web.public import RequestContext
from module_ai.controller.admin.chat.vo.action_resp_vo import ActionRespVO
from module_ai.controller.admin.chat.vo.chat_send_req_vo import ChatSendReqVO
from module_ai.controller.admin.chat.vo.conversation_create_req_vo import ConversationCreateReqVO
from module_ai.controller.admin.chat.vo.conversation_page_req_vo import ConversationPageReqVO
from module_ai.controller.admin.chat.vo.history_query_req_vo import HistoryQueryReqVO
from module_ai.controller.admin.chat.vo.turn_key_req_vo import TurnKeyReqVO
from module_ai.controller.admin.usage.vo.usage_query_req_vo import UsageQueryReqVO
from module_ai.dal.dataobject.action.ai_action_do import AiActionDO
from module_ai.dal.dataobject.chat.ai_message_do import AiMessageDO
from module_ai.dal.dataobject.model.ai_model_do import AiModelDO
from module_ai.dal.dataobject.provider.ai_provider_do import AiProviderDO
from module_ai.dal.dataobject.tool.ai_tool_policy_do import AiToolPolicyDO
from module_ai.dal.mapper.action.ai_action_mapper import AiActionMapper
from module_ai.dal.mapper.chat.ai_conversation_mapper import AiConversationMapper
from module_ai.dal.mapper.chat.ai_message_mapper import AiMessageMapper
from module_ai.dal.mapper.model.ai_model_mapper import AiModelMapper
from module_ai.dal.mapper.provider.ai_provider_mapper import AiProviderMapper
from module_ai.dal.mapper.tool.ai_tool_policy_mapper import AiToolPolicyMapper
from module_ai.dal.mapper.usage.ai_usage_mapper import AiUsageMapper
from module_ai.definitions.constants.error_code_constants import ErrorCodeConstants as Errors
from module_ai.framework.chat.action_receipt_builder import ActionReceiptBuilder
from module_ai.framework.chat.chat_stream import ChatStream
from module_ai.framework.tool.catalog_resource import CatalogResource
from module_ai.service.action.action_service_impl import ActionServiceImpl
from module_ai.service.chat.chat_service_impl import ChatServiceImpl
from module_ai.service.usage.usage_service_impl import UsageServiceImpl
from module_ai.util.tool.argument_utils import ArgumentUtils


@pytest.fixture
def mysql_target():
    if "DUSHAN_SYSTEM_RESOURCES" not in os.environ:
        pytest.skip("需要独立 MySQL 资源")
    root = Path(__file__).resolve().parents[3]
    with owned_mysql_database(
        resource_value=os.environ["DUSHAN_SYSTEM_RESOURCES"],
        default_prefix="ai_",
        purpose="ai_chat",
        repo_root=root,
        sql_files=[root / "dushan-backend/sql/mysql/ai/00_module_ai.sql"],
    ) as (resources, name, _):
        url = f"mysql+aiomysql://root@127.0.0.1:{resources['mysql_port']}/{name}?charset=utf8mb4"
        yield url, owned_mysql_checkout(resources, name)


@pytest.fixture
async def case(mysql_target, translations, error_texts):
    mysql_url, checkout = mysql_target
    config = ConfigFactory.values()
    opts = config["config"]["models"]["database"]
    opts.update(
        enabled=True,
        health_check_enabled=False,
        replication_check_enabled=False,
        id_strategy="snowflake",
        snowflake_machine_id=777,
        slow_query_enabled=False,
        sources=[
            dict(name="primary", role="primary", url=mysql_url, weight=1, pool=None, tls=None)
        ],
    )
    db = SessionProvider(DatabaseSettings.model_validate(opts))
    page = SqlPaginator(PageSettings.model_validate(config["page"]))
    chat = ChatServiceImpl()
    actions = ActionServiceImpl()
    actions.receipts = chat.receipts = ActionReceiptBuilder()
    actions.receipts.translator = translations
    actions.receipts.errors = error_texts
    actions.receipts.dates = DateUtils(
        ConfigFactory.build(DateTimeOptions, "datetime", timezone="Asia/Shanghai")
    )
    actions.receipts.resource = CatalogResource()
    usage = UsageServiceImpl()
    owner = SimpleNamespace(
        realm=SecurityRealm.ACCOUNT,
        domain="admin",
        account_id="75",
        authorization_revision="v1",
        family_id="original",
    )
    scope = SimpleNamespace(grant=DataGrant(all_data=True))
    access = SimpleNamespace(
        execution_key=lambda: scope,
        current=lambda: scope,
        has_workload_context=lambda: False,
        is_exempt=lambda *args: False,
        authorize_action=lambda *args: None,
        settings=SimpleNamespace(in_clause_chunk_size=20),
    )
    mappers = [
        AiConversationMapper(),
        AiMessageMapper(),
        AiActionMapper(),
        AiModelMapper(),
        AiProviderMapper(),
        AiToolPolicyMapper(),
        AiUsageMapper(),
    ]
    for mapper in mappers:
        mapper.session_provider = db
        mapper.paginator = page
    (
        chat.conversations,
        chat.message_mapper,
        chat.actions,
        chat.models,
        chat.providers,
        chat.policies,
        usage.usage,
    ) = mappers
    chat.access = access
    actions.chat = usage.chat = chat
    actions.actions = chat.actions
    actions.messages = chat.message_mapper
    actions.policies = chat.policies
    actions.conversations = chat.conversations
    chat.database = actions.database = usage.database = db
    actions.security = chat.security = SimpleNamespace(require=lambda: owner)
    actions.permissions = chat.permissions = AsyncMock()
    chat.permissions.allowed_policies.return_value = {"send", "confirm"}
    actions.models = chat.model_service = AsyncMock()
    actions.models.load_limits.return_value = Limits(
        enabled=True,
        mode="read_write",
        max_steps=6,
        max_tool_calls=5,
        max_input_bytes=131072,
        max_output_tokens=2048,
        max_total_tokens=150000,
        tool_limit=3,
        result_bytes=8192,
        turn_seconds=90,
        tool_seconds=10,
        confirm_seconds=30,
    )
    actions.settings = actions.receipts.settings = AiSettings(
        enabled=True,
        active_kid="test",
        master_keys={"test": base64.b64encode(secrets.token_bytes(32)).decode()},
        private_origins=[],
    )
    actions.tools = AsyncMock()
    actions.tools.execute_claimed.return_value = ToolResult(
        data=True, returned=1, omitted=(), truncated=False, target_request_id="e" * 32
    )
    registry = DataPermissionRegistry([m.model for m in mappers])
    async with verified_lifespan(db.lifespan(), checkout):
        connection = HTTPConnection({"type": "http", "headers": [(b"accept-language", b"zh-CN")]})
        with (
            RequestContext.bind(connection, uuid4().hex, "127.0.0.1"),
            db.use_session_policy(DataPermissionPolicy(registry, access)),
            db.scope(),
        ):
            provider = await chat.providers.insert(
                AiProviderDO(
                    code="demo",
                    name="演示",
                    protocol="chat_completions",
                    base_url="https://model.invalid",
                    key_cipher="test",
                    key_kid="test",
                    status=1,
                )
            )
            model = await chat.models.insert(
                AiModelDO(
                    provider_id=provider.id,
                    name="模型",
                    remote_name="test",
                    remote_hash="0" * 64,
                    context_tokens=160000,
                    output_tokens=2048,
                    status=1,
                )
            )
            await chat.policies.insert(
                AiToolPolicyDO(scope_code="admin", version=1, grants_json="[]")
            )
            create = ConversationCreateReqVO(model_id=str(model.id), request_id=uuid4().hex)
            conv = str(await chat.create(create))
            yield SimpleNamespace(
                chat=chat,
                actions=actions,
                db=db,
                usage=usage,
                owner=owner,
                scope=scope,
                create=create,
                conv=conv,
                tools=actions.tools,
            )


def question(c, text="请处理"):
    return ChatSendReqVO(conversation_id=c.conv, request_id=uuid4().hex, text=text)


def key(turn):
    return TurnKeyReqVO(conversation_id=str(turn.conversation_id), request_id=turn.request_id)


def command():
    # 冻结摘要向量同时覆盖 Unicode、显式 null、版本和十进制 ID。
    props = {
        name: {}
        for name in "id ids requestId clientId version name logoUrl sort mobile apiKey nested remark".split()
    }
    props["status"] = {"maximum": 1}
    spec = ToolSpec(
        route_key="PUT /admin-api/product/brand/update",
        definition_hash="a" * 64,
        effect="write",
        summary="编辑品牌",
        input_schema={"properties": {"body": {"properties": props}}},
    )
    return PreparedCall(
        spec=spec,
        policy_version=1,
        snapshot=PreviewSnapshot(
            names=(), related={}, removed={}, current={}, current_names={}, unread=(), unchanged=()
        ),
        normalized=NormalizedCall(
            route_key=spec.route_key,
            definition_hash=spec.definition_hash,
            path={},
            query={},
            body=dict(id="83001", version=3, name="青石", logoUrl=None, sort=8, status=1),
        ),
        argument_hash="09e9d25769a875895ff5f847f4561d196033de8878ed9fb1a7fd5ed3a8030a4e",
    )


@pytest.fixture
def preview_case(translations, error_texts):
    # 复用实库的命令与翻译，在没有 MySQL 时也验证加密提案和两个返回入口。
    builder = ActionReceiptBuilder()
    builder.dates = DateUtils(
        ConfigFactory.build(DateTimeOptions, "datetime", timezone="Asia/Shanghai")
    )
    builder.translator = translations
    builder.errors = error_texts
    builder.resource = CatalogResource()
    builder.settings = AiSettings(
        enabled=True,
        active_kid="test",
        master_keys={"test": base64.b64encode(secrets.token_bytes(32)).decode()},
        private_origins=[],
    )
    call = command()
    row = AiActionDO(
        id=43,
        user_id=75,
        family_hash="b" * 64,
        message_id=42,
        args_kid="test",
        policy_version=call.policy_version,
        route_key=call.spec.route_key,
        definition_hash=call.spec.definition_hash,
        argument_hash=call.argument_hash,
        expires_at=datetime(2030, 1, 1),
        state="pending",
    )
    connection = HTTPConnection({"type": "http", "headers": [(b"accept-language", b"zh-CN")]})
    with RequestContext.bind(connection, uuid4().hex, "127.0.0.1"):
        yield builder, call, row


def read(path, data, *parameters):
    return ReadRecord(
        route_key=f"GET /admin-api/{path}", parameters=parameters, data=data, omitted=()
    )


def preview_command(call, row, route_key, **params):
    section = "query" if route_key.startswith("DELETE ") else "body"
    schema = call.spec.input_schema
    if section == "query":
        schema["properties"]["query"] = {"properties": {}}
    for name in params:
        schema["properties"][section]["properties"].setdefault(name, {})
    spec = call.spec.model_copy(update={"route_key": route_key})
    cmd = call.normalized.model_copy(
        update={
            "route_key": route_key,
            "body": params if section == "body" else None,
            "query": params if section == "query" else {},
        }
    )
    row.route_key = route_key
    row.argument_hash = ArgumentUtils.digest(cmd.model_dump(by_alias=True))
    return call.model_copy(
        update={"spec": spec, "normalized": cmd, "argument_hash": row.argument_hash}
    )


def round_trip(builder, row, saved):
    cipher, aad = builder.cipher(row)
    nonce = secrets.token_bytes(12)
    sealed = cipher.encrypt(nonce, saved.model_dump_json(by_alias=False).encode(), aad)
    row.args_cipher = base64.b64encode(nonce + sealed).decode("ascii")
    decoded = builder.decode(row)
    assert decoded == saved
    proposal = builder.proposal(row, saved)
    receipt = builder.receipt(row, decoded, datetime(2026, 1, 1))
    assert receipt.targets == proposal.targets and receipt.preview == proposal.preview
    return proposal


def test_action_name_follows_request_language_only_for_the_user(preview_case):
    builder, call, row = preview_case
    saved = builder.with_snapshot(call, ())
    now = datetime(2026, 1, 1)
    assert round_trip(builder, row, saved).summary == "编辑品牌"
    assert builder.receipt(row, saved, now).summary == "编辑品牌"
    assert builder.history(row, now).startswith("【操作记录】编辑品牌")
    connection = HTTPConnection({"type": "http", "headers": [(b"accept-language", b"en-US")]})
    with RequestContext.bind(connection, uuid4().hex, "127.0.0.1"):
        assert builder.proposal(row, saved).summary == "Edit brand"
        assert builder.receipt(row, saved, now).summary == "Edit brand"
        assert builder.history(row, now).startswith("【操作记录】编辑品牌")
        builder._entries = {}
        assert builder.proposal(row, saved).summary == "编辑品牌"


@pytest.mark.parametrize(
    "operation",
    ["PUT /admin-api/system/user/update-status", "DELETE /admin-api/system/user/delete"],
)
@pytest.mark.parametrize("order", ["staff_first", "member_first", "member_only", "nested"])
def test_preview_matches_only_staff_resource(preview_case, operation, order):
    builder, call, row = preview_case
    params = {"id": "83001"}
    if operation.startswith("PUT"):
        params["status"] = 0
    call = preview_command(call, row, operation, **params)
    staff = read("system/user/get", {"id": 83001, "nickname": "渡山销售", "status": 1})
    member = read("member/user/get", {"id": "83001", "nickname": "渡山一号", "status": 0})
    reads = {
        "staff_first": (staff, member),
        "member_first": (member, staff),
        "member_only": (member,),
        "nested": (
            read(
                "system/user/get",
                {"id": 9, "account": member.data, "page": {"items": [member.data]}},
            ),
        ),
    }[order]
    saved = builder.with_snapshot(call, reads)
    proposal = round_trip(builder, row, saved)
    found = order in ("staff_first", "member_first")
    assert proposal.targets[0].id == "83001"
    assert proposal.targets[0].name == ("渡山销售" if found else None)
    assert "渡山一号" not in saved.model_dump_json()
    if "status" in params:
        status = proposal.preview[-1]
        assert status.current_text == ("开启" if found else None)
        assert status.value_text == "关闭" and not status.unchanged


def test_same_name_transfer_and_unchanged_writes(preview_case):
    builder, call, row = preview_case
    call = preview_command(
        call,
        row,
        "PUT /admin-api/system/user/update",
        id="83001",
        nickname="渡山销售",
        deptId="301",
    )
    reads = (
        read(
            "system/user/get",
            {"id": 83001, "nickname": "渡山销售", "deptId": 201, "deptName": "销售部"},
        ),
        read("system/dept/simple-list", [{"id": 301, "name": "销售部"}]),
        read(
            "member/user/get",
            {"id": 301, "name": "同号会员", "deptId": 301, "deptName": "错误配对"},
        ),
    )
    proposal = round_trip(builder, row, builder.with_snapshot(call, reads))
    nickname, dept = proposal.preview[-2:]
    assert (dept.current_text, dept.value_text) == ("销售部 (#201)", "销售部 (#301)")
    assert not dept.unchanged and nickname.unchanged and nickname.current_text == "渡山销售"


def test_projected_targets_and_current_values(preview_case):
    builder, call, row = preview_case
    call = preview_command(call, row, "PUT /admin-api/member/user/update", **call.normalized.body)
    call.spec.input_schema["properties"].update(
        path={"properties": {"groupId": {"description": "分组编号"}}},
        query={"properties": {"ids": {}}},
    )
    call.spec.input_schema["properties"]["body"]["properties"].update(
        tagIds={}, enabled={}, items={}
    )
    call.normalized.path.update(groupId=7)
    call.normalized.query.update(ids=["8", 9])
    call.normalized.body.update(tagIds=[7, "10"], enabled=True, items=[], remark="new")
    reads = (
        read(
            "member/user/page",
            {
                "items": [
                    {"id": 83001, "name": "上次", "version": 2},
                    {"id": "8", "entryNo": "登记单", "status": 1},
                ]
            },
        ),
        read("member/group/page", {"items": [{"id": "7", "title": "分组"}]}),
        read(
            "member/tag/list",
            [
                {
                    "id": 7,
                    "name": "标签",
                    "children": [{"id": 10, "name": " ", "title": "另一标签", "nickname": "次选"}],
                }
            ],
        ),
        read(
            "member/user/get",
            {
                "id": "83001",
                "name": "本次",
                "status": 0,
                "enabled": False,
                "items": [3],
                "sort": 0,
                "remark": "",
                "extra": "不应保存",
            },
        ),
    )
    saved = builder.with_snapshot(call, reads)
    proposal = builder.proposal(row, saved)
    assert proposal.target_count == 3
    assert [(v.label, v.id, v.name) for v in proposal.targets] == [
        ("编号列表", "8", "登记单"),
        ("编号列表", "9", None),
        ("编号", "83001", "本次"),
    ]
    fields = {field.field: field for field in proposal.preview}
    assert fields["path.groupId"].value_text == "分组"
    assert fields["body.tagIds"].value_text == "标签、另一标签"
    current = {field.field: field.current_text for field in proposal.preview}
    assert current["body.status"] == "关闭" and current["body.sort"] == "0"
    assert current["body.enabled"] == "否" and current["body.remark"] == ""
    assert current["body.version"] is None and current["body.items"] == "3"
    assert "query.ids.length" not in current
    assert "不应保存" not in saved.model_dump_json()


def test_name_priority_and_no_secondary_current_values(preview_case):
    builder, call, row = preview_case
    keys = [
        "name",
        "title",
        "nickname",
        "displayName",
        "entryNo",
        "orderNo",
        "code",
        "label",
        "username",
    ]
    call.normalized.body.clear()
    call.normalized.body.update(ids=list(range(1, 11)), status=0)
    records = [
        {"id": str(index + 1), "status": 1, **{k: k for k in reversed(keys[index:])}}
        for index in range(10)
    ]
    proposal = builder.proposal(
        row, builder.with_snapshot(call, (read("product/brand/page", records),))
    )
    assert [t.name for t in proposal.targets] == [*keys, None]
    assert all(field.current_text is None for field in proposal.preview)


@pytest.mark.parametrize(
    ("paired", "expected"),
    [
        ({}, "#123（未查到名称）"),
        (
            {
                "customerName": "渡山二号",
                "customerNickname": "渡山二号昵称",
                "customerTitle": "渡山二号标题",
            },
            "渡山二号",
        ),
        (
            {
                "customerName": " ",
                "customerNickname": "渡山二号昵称",
                "customerTitle": "渡山二号标题",
            },
            "渡山二号昵称",
        ),
        ({"customerNickname": "", "customerTitle": "渡山二号标题"}, "渡山二号标题"),
    ],
)
def test_receivable_title_never_names_its_customer(preview_case, paired, expected):
    builder, call, row = preview_case
    call = preview_command(call, row, "POST /admin-api/crm/receivable/create", customerId="123")
    reads = (
        read("crm/receivable/page", {"id": 9, "customerId": 123, "title": "实训首期款", **paired}),
        read(
            "crm/follow-up/page",
            {"id": 123, "customerId": 123, "customerName": "无关名称", "name": "其他联系人"},
        ),
    )
    saved = builder.with_snapshot(call, reads)
    proposal = builder.proposal(row, saved)
    assert not proposal.targets and proposal.target_count == 0
    assert proposal.preview[0].value_text == expected
    assert proposal.preview[0].current_text is None
    assert "实训首期款" not in saved.model_dump_json()


def test_related_fields_only_describe_changes_to_the_main_record(preview_case):
    builder, call, row = preview_case
    call = preview_command(
        call, row, "PUT /admin-api/system/user/update", id="83001", deptId=3, postIds=["4", 5, 6]
    )
    reads = (
        read(
            "system/user/get",
            {"id": 83001, "name": "渡山销售", "deptId": "2", "deptName": "旧部门", "postIds": [9]},
        ),
        read(
            "system/dept/list",
            {"items": [{"id": 2, "name": "别处读到的旧名"}, {"id": "3", "name": "新部门"}]},
        ),
        read("system/dept/post/page", {"items": [{"id": 4, "name": "主管"}]}),
        read("system/user/page", {"items": [{"id": 8, "postId": "6", "postName": "编辑"}]}),
    )
    saved = builder.with_snapshot(call, reads)
    proposal = builder.proposal(row, saved)
    assert proposal.target_count == 1
    assert [(item.id, item.name) for item in proposal.targets] == [("83001", "渡山销售")]
    fields = {field.field: field for field in proposal.preview}
    dept = fields["body.deptId"]
    assert (dept.current_text, dept.value_text) == ("旧部门", "新部门")
    roles = fields["body.postIds"]
    assert (
        roles.current_text is None
        and roles.value_text == "新增：主管、#5（未查到名称）、编辑\n去掉：#9（未查到名称）"
    )
    assert "别处读到的旧名" not in saved.model_dump_json()
    connection = HTTPConnection({"type": "http", "headers": [(b"accept-language", b"en-US")]})
    with RequestContext.bind(connection, uuid4().hex, "127.0.0.1"):
        english = builder.proposal(row, saved)
    assert (
        english.preview[-1].value_text
        == "Added: 主管, #5 (name not found), 编辑\nRemoved: #9 (name not found)"
    )


@pytest.mark.parametrize(
    ("old_id", "expected"),
    [(3, "新部门"), ("3", "新部门"), ("123", "123")],
)
def test_related_current_uses_same_display_or_original_id(preview_case, old_id, expected):
    builder, call, row = preview_case
    call = preview_command(call, row, "PUT /admin-api/system/user/update", id="83001", deptId="3")
    reads = (
        read("system/user/get", {"id": "83001", "deptId": old_id}),
        read("system/dept/get", {"id": 3, "name": "新部门"}),
    )
    dept = builder.proposal(row, builder.with_snapshot(call, reads)).preview[-1]
    assert (dept.current_text, dept.value_text) == (expected, "新部门")
    assert dept.unchanged is (str(old_id) == "3")


def test_text_keys_and_invalid_ids_are_not_references(preview_case):
    builder, call, row = preview_case
    request_id = "9abf" * 8
    call.normalized.body.clear()
    call.normalized.body.update(requestId=request_id, clientId="app-demo", id="1" * 20)
    reads = (
        read(
            "product/brand/page",
            [
                {"id": request_id, "name": "无效目标"},
                {"clientId": "app-demo", "clientName": "应用"},
            ],
        ),
    )
    proposal = builder.proposal(row, builder.with_snapshot(call, reads))
    assert not proposal.targets and proposal.target_count == 0
    assert all(
        field.value_text is None and field.current_text is None for field in proposal.preview
    )
    call.normalized.body.update(ids=[0, "1" * 19, "1" * 20, -1, True, 1.2, "123x", ""])
    proposal = builder.proposal(row, builder.with_snapshot(call, reads))
    assert [target.id for target in proposal.targets] == ["0", "1" * 19]
    assert proposal.target_count == 2


def test_all_related_ids_survive_sealing(preview_case):
    builder, call, row = preview_case
    call = preview_command(
        call,
        row,
        "POST /admin-api/system/permission/assign-user-role",
        userId="83001",
        roleIds=list(range(101, 122)),
    )
    records = [{"id": i, "name": f"角色{i}"} for i in range(101, 122)]
    saved = builder.with_snapshot(
        call,
        (
            read("system/permission/role/page", {"items": records[:20]}),
            read("system/permission/role/page", {"items": records[20:]}),
        ),
    )
    proposal = round_trip(builder, row, saved)
    assert proposal.target_count == 0
    roles = proposal.preview[-1]
    assert roles.value_text == "、".join(f"角色{i}" for i in range(101, 121)) + "（共 21 项）"
    assert [(v.id, v.name) for v in roles.references] == [
        (str(r["id"]), r["name"]) for r in records
    ]
    assert roles.current_text is None
    assert "角色121" in saved.model_dump_json()


def test_null_reference_never_uses_names(preview_case):
    builder, call, row = preview_case
    call = preview_command(call, row, "POST /admin-api/infra/websocket/send-to-user", userId="42")
    saved = builder.with_snapshot(
        call,
        (
            read("system/user/get", {"id": 42, "nickname": "同号员工"}),
            read("infra/websocket/status", {"userId": 42, "userName": "不可推断"}),
        ),
    )
    field = builder.proposal(row, saved).preview[0]
    assert field.value == '"42"' and field.value_text is None and not field.references


def test_unchanged_is_type_aware_and_requires_an_original(preview_case):
    builder, call, row = preview_case
    call = preview_command(
        call,
        row,
        "PUT /admin-api/system/user/update",
        id="7",
        status=0,
        remark=None,
        nickname="",
        postIds=["2", "1"],
    )
    reads = (
        read("system/user/get", {"id": 7, "status": False, "remark": None, "postIds": [2, 1]}),
    )
    proposal = round_trip(builder, row, builder.with_snapshot(call, reads))
    same = {p.field for p in proposal.preview if p.unchanged}
    assert same == {"body.id", "body.remark", "body.postIds"}


def test_limited_targets_missing_names_and_create(preview_case):
    builder, call, row = preview_case
    request = preview_command(call, row, "POST /admin-api/product/brand/create", name="新增")
    create = builder.proposal(
        row,
        builder.with_snapshot(
            request, (read("product/brand/page", {"items": [{"id": 1, "name": "其他"}]}),)
        ),
    )
    assert create.targets == () and create.target_count == 0
    assert create.preview[0].current_text is None
    call = preview_command(
        call,
        row,
        "PUT /admin-api/product/brand/update",
        name="新名",
        ids=list(range(1, 24)),
        id="42",
    )
    proposal = builder.proposal(
        row,
        builder.with_snapshot(
            call, (read("product/brand/page", {"items": [{"id": 42, "name": "旧名"}]}),)
        ),
    )
    assert proposal.target_count == 24
    assert [t.id for t in proposal.targets] == [str(i) for i in range(1, 24)] + ["42"]
    assert all(t.name is None for t in proposal.targets[:-1])
    assert proposal.targets[-1].name == "旧名"
    assert proposal.preview[0].current_text == "旧名"


@pytest.mark.parametrize("source", ["name", "code", "username"])
def test_encrypted_preview_round_trip_and_safe_history(preview_case, source):
    builder, call, row = preview_case
    builder.verify(call)
    call = preview_command(
        call,
        row,
        "PUT /admin-api/system/user/update",
        **call.normalized.body,
        deptId="5",
        postIds=["6", "7"],
    )
    reads = (
        read(
            "system/user/get",
            {
                "id": 83001,
                source: "查询名称",
                "status": 0,
                "mobile": "未使用字段",
                "deptId": 3,
                "deptNickname": "旧部门",
            },
        ),
        read("system/dept/get", {"id": 5, "name": "新部门"}),
        read("system/dept/post/get", {"id": 6, "username": "敏感关联名称"}),
    )
    saved = builder.with_snapshot(call, reads)
    builder.verify(saved)
    assert saved.argument_hash == call.argument_hash and saved.normalized == call.normalized
    assert "未使用字段" not in saved.model_dump_json()
    proposal = round_trip(builder, row, saved)
    now = datetime(2026, 1, 1)
    receipt = builder.receipt(row, saved, now)
    history = builder.history(row, now)
    assert ("查询名称" in history) == (source == "name")
    assert "新部门" in history and "改动对象=新部门" not in history
    assert "敏感关联名称" not in history
    event = AiEvent(v=1, seq=1, type="waiting", request_id="a" * 32, data=proposal)
    data = next(
        line[6:]
        for line in ChatStream._encode(event, builder.errors).splitlines()
        if line.startswith(b"data: ")
    )
    for result in (json.loads(data)["data"], ActionRespVO.model_validate(receipt).to_response()):
        assert result["targetCount"] == 1
        assert result["targets"] == [{"label": "编号", "id": "83001", "name": "查询名称"}]
        fields = {field["field"]: field for field in result["preview"]}
        assert fields["body.status"]["unchanged"] is False
        assert fields["body.status"]["currentText"] == "关闭"
        assert fields["body.status"]["valueText"] == "开启"
        assert fields["body.deptId"]["currentText"] == "旧部门"
        assert fields["body.deptId"]["valueText"] == "新部门"
        assert fields["body.postIds"]["valueText"] == "敏感关联名称、#7（未查到名称）"
    connection = HTTPConnection({"type": "http", "headers": [(b"accept-language", b"en-US")]})
    with RequestContext.bind(connection, uuid4().hex, "127.0.0.1"):
        english = builder.receipt(row, saved, now)
        assert english.targets[0].label == "ID"
        status = next(field for field in english.preview if field.field == "body.status")
        assert status.current_text == "Disabled" and status.value_text == "Enabled"
        assert english.preview[-1].value_text == "敏感关联名称, #7 (name not found)"


async def propose(c):
    turn = await c.chat.begin(question(c))
    reads = (
        read(
            "product/brand/page",
            {"items": [{"id": 83001, "name": "青石原名", "status": 0, "logoUrl": "old.png"}]},
        ),
    )
    proposal = await c.actions.save(turn, command(), reads)
    pending = (await c.actions.turn(key(turn))).action
    assert pending.state == "pending"
    assert pending.targets == proposal.targets and pending.target_count == 1
    assert pending.targets[0].name == "青石原名"
    assert pending.preview == proposal.preview and pending.preview[-1].current_text == "关闭"
    assert {v.field: v.value for v in proposal.preview}["body.logoUrl"] == "null"
    assert proposal.preview[-1].label == "状态"
    assert proposal.preview[-1].value_text == "开启"
    assert not c.tools.execute_claimed.await_count
    return turn, Decision(id=proposal.id, argument_hash=proposal.argument_hash, decision="approve")


async def decide(c, d):
    result = await c.actions.claim(d)
    if isinstance(result, Claim):
        return await c.actions.dispatch_once(result)
    return result


async def test_preview_uses_declared_enum(case):
    call = command()
    call.spec.input_schema["properties"]["body"]["properties"].update(
        {
            "status": {"description": "状态，参见 AnnouncementStatusEnum 枚举类"},
            "channels": {"description": "通知渠道,参见 NotificationChannelEnum 枚举类"},
            "action": {"description": "操作类型，参见 MemberTagActionEnum"},
            "grantTypes": {"description": "授权类型，参见 OAuth2GrantTypeEnum 枚举"},
        }
    )
    call.normalized.body.update(
        channels=["INTERNAL", "SMS"], action="remove", grantTypes=["password"]
    )
    digest = ArgumentUtils.digest(call.normalized.model_dump(by_alias=True))
    call = call.model_copy(update={"argument_hash": digest})
    turn = await case.chat.begin(question(case))
    current = {"id": "83001", "status": 0, "logoUrl": None, "channels": [], "grantTypes": []}
    proposal = await case.actions.save(
        turn, call, (read("product/brand/page", {"items": [current]}),)
    )
    fields = {f.field: f for f in proposal.preview}
    field = fields["body.status"]
    assert (field.label, field.value, field.value_text) == ("状态", "1", "待发布")
    assert field.current_text == "草稿"
    assert fields["body.channels"].label == "通知渠道"
    assert fields["body.channels"].value_text == "站内信、短信"
    assert fields["body.action"].value_text == "移出"
    connection = HTTPConnection({"type": "http", "headers": [(b"accept-language", b"en-US")]})
    with RequestContext.bind(connection, uuid4().hex, "127.0.0.1"):
        preview = (await case.actions.turn(key(turn))).action.preview
    english = {f.field: f for f in preview}
    assert english["body.status"].value_text == "Pending publication"
    assert english["body.status"].current_text == "Draft"
    assert english["body.channels"].value_text == "In-app message, SMS"
    assert english["body.action"].value_text == "Remove tag"
    assert english["body.grantTypes"].value_text == "Password"


async def test_approve(case):
    turn, d = await propose(case)
    claim = await case.actions.claim(d)
    result = await case.actions.dispatch_once(claim)
    assert result.state == "succeeded" and result.note is None
    assert (await decide(case, d)) == result
    assert case.tools.execute_claimed.await_count == 1
    assert (await case.actions.turn(key(turn))).state == "completed"
    for replay in (claim, Claim(action_id=d.id)):
        with pytest.raises(ServiceException) as exc:
            await case.actions.dispatch_once(replay)
        assert exc.value.error_code == Errors.ACTION_DECIDED
    case.tools.execute_claimed.assert_awaited_once()


@pytest.mark.parametrize(
    "route",
    [
        "pay/refund/create",
        "pay/refund/retry",
        "trade/refund/review",
        "trade/refund/resume",
        "trade/refund/retry",
    ],
)
async def test_refund_submission_note_survives_replay_and_follow_up(case, route):
    call = command()
    route_key = f"POST /admin-api/{route}"
    spec = call.spec.model_copy(update={"route_key": route_key, "summary": "退款操作"})
    normalized = call.normalized.model_copy(update={"route_key": route_key, "body": {"id": "123"}})
    digest = ArgumentUtils.digest(normalized.model_dump(by_alias=True))
    call = call.model_copy(update={"spec": spec, "normalized": normalized, "argument_hash": digest})
    turn = await case.chat.begin(question(case, "请提交退款操作"))
    refund = read(f"{route.split('/')[0]}/refund/get", {"id": "123"})
    proposal = await case.actions.save(turn, call, (refund,))
    assert (await case.actions.read(proposal.id)).note is None
    decision = Decision(id=proposal.id, argument_hash=digest, decision="approve")
    tool = case.tools.execute_claimed
    tool.return_value = tool.return_value.model_copy(update={"data": {"state": "PROCESSING"}})
    result = await decide(case, decision)
    assert result.state == "succeeded"
    assert result.note == "已提交，退款是否到账请到退款单核对。"
    assert (await decide(case, decision)) == result
    assert (await case.actions.turn(key(turn))).action.note == result.note
    connection = HTTPConnection({"type": "http", "headers": [(b"accept-language", b"en-US")]})
    with RequestContext.bind(connection, uuid4().hex, "127.0.0.1"):
        assert "Check the refund record" in (await case.actions.read(proposal.id)).note
    follow = await case.chat.begin(question(case, "款项到账了吗？"))
    assert result.note in follow.history[-1].text
    assert "PROCESSING" not in follow.history[-1].text
    tool.assert_awaited_once()


async def test_follow_up_uses_only_current_authorized_receipt_preview(case):
    c = case
    turn = await c.chat.begin(question(c, "把品牌改成青石新作"))
    call = command()
    call.normalized.body.update(
        name="青石新作",
        mobile="hidden-mobile",
        apiKey="hidden-key",
        nested={"email": "hidden-nested"},
        remark="hidden-long" * 60,
    )
    digest = ArgumentUtils.digest(call.normalized.model_dump(by_alias=True))
    proposal = await c.actions.save(
        turn,
        call.model_copy(update={"argument_hash": digest}),
        (
            read(
                "product/brand/page",
                {
                    "id": 83001,
                    "name": "青石原名",
                    "mobile": "hidden-original",
                    "logoUrl": None,
                    "nested": {"email": "hidden-old"},
                },
            ),
        ),
    )
    decision = Decision(id=proposal.id, argument_hash=digest, decision="approve")
    await decide(c, decision)
    follow = await c.chat.begin(question(c, "刚才改好了吗？"))
    assert [m.role for m in follow.history] == ["user", "assistant"]
    question_text, record = (m.text for m in follow.history)
    assert question_text == turn.text
    assert record.startswith("【操作记录】编辑品牌") and "结果：成功" in record
    assert "改动对象=青石原名" in record
    assert "名称=青石新作" in record and "状态=开启" in record
    assert all(v not in record for v in ("hidden-", digest, call.spec.route_key, str(proposal.id)))
    assert (await c.actions.turn(key(turn))).answer == ""
    await c.chat.finish(follow, "failed", None, 123)
    conv = await c.chat.conversations.select_by_id(int(c.conv))
    size = len((turn.text + record).encode())
    revision = await c.chat._revision()
    assert not await c.chat._history(conv, revision, size - 1)
    assert await c.chat._history(conv, revision, size) == follow.history
    c.owner.authorization_revision = "v2"
    after = await c.chat.begin(question(c))
    assert not after.history
    await c.chat.finish(after, "cancelled", None, None)
    c.owner.authorization_revision = "v1"
    await c.chat.policies.update_by_condition({"version": 2}, AiToolPolicyDO.scope_code == "admin")
    assert not (await c.chat.begin(question(c))).history
    c.tools.execute_claimed.assert_awaited_once()


@pytest.mark.parametrize("reject", [True, False])
async def test_pending_rejected_and_expired_history(case, reject, monkeypatch):
    c = case
    turn, d = await propose(c)
    conv = await c.chat.conversations.select_by_id(int(c.conv))
    revision = await c.chat._revision()
    pending = await c.chat._history(conv, revision, 4096)
    assert "待本人确认" in pending[-1].text
    with pytest.raises(ServiceException) as exc:
        await c.chat.begin(question(c))
    assert exc.value.error_code == Errors.TURN_BUSY
    if reject:
        await decide(c, d.model_copy(update={"decision": "reject"}))
        expected = "已拒绝"
    else:
        expiry = (await c.actions.read(d.id)).expires_at
        monkeypatch.setattr(c.chat, "now", AsyncMock(return_value=expiry))
        expected = "已过期"
    history = (await c.chat.begin(question(c))).history
    assert history[0].text == turn.text
    assert expected in history[1].text and "未执行" in history[1].text
    c.tools.execute_claimed.assert_not_awaited()


async def test_history_and_recovery(case):
    c = case
    assert await c.chat.create(c.create) == int(c.conv)
    assert (await c.chat.options()).models[0].provider_name == "演示"
    assert (await c.chat.page(ConversationPageReqVO(page=1, page_size=10))).items[0].id == c.conv
    page_query = ConversationPageReqVO(page=1, page_size=10)
    assert (await c.chat.page(page_query)).items[0].title is None
    req = question(c, "甲乙😀" * 19)
    first = await c.chat.begin(req)
    for again, expected in [
        (req, Errors.REQUEST_EXISTS),
        (req.model_copy(update={"text": "另一个问题"}), Errors.REQUEST_CONFLICT),
        (question(c), Errors.TURN_BUSY),
    ]:
        with pytest.raises(ServiceException) as exc:
            await c.chat.begin(again)
        assert exc.value.error_code == expected
    with pytest.raises(ServiceException) as exc:
        await c.chat.delete(int(c.conv))
    assert exc.value.error_code == Errors.TURN_BUSY
    text = "全文" * 10922 + "tail"
    assert len(text.encode()) == 65536
    await c.chat.finish(first, "completed", text, None)
    for state in ("failed", "cancelled"):
        turn = await c.chat.begin(question(c, "不应进入历史"))
        assert [m.text for m in turn.history] == [req.text, text]
        await c.chat.finish(turn, state, None, 123)
    assert (await c.chat.page(page_query)).items[0].title == req.text[:40]
    c.owner.authorization_revision = "v2"
    next_turn = await c.chat.begin(question(c))
    assert not next_turn.history
    assert (await c.actions.turn(key(first))).answer == text
    await c.chat.finish(next_turn, "completed", "新版本", None)
    await c.chat.policies.update_by_condition({"version": 2}, AiToolPolicyDO.scope_code == "admin")
    orphan = await c.chat.begin(question(c))
    assert not orphan.history
    await c.usage.started(orphan, 1)
    await c.chat.message_mapper.update_by_condition(
        {"deadline_at": await c.chat.now()}, AiMessageDO.id == orphan.message_id
    )
    assert (await c.actions.turn(key(orphan))).state == "unknown"
    assert (await c.chat.message_mapper.select_by_id(orphan.message_id)).state == "running"
    query = HistoryQueryReqVO(conversation_id=c.conv, page=1, page_size=20)
    page = await c.chat.messages(query)
    assert page.items[0].state == page.items[1].state == "unknown"
    assert page.items[-2].text == text
    turn = await c.chat.begin(question(c))
    assert (await c.chat.message_mapper.select_by_id(orphan.message_id)).state == "unknown"
    await c.chat.finish(turn, "completed", "成功", None)
    await c.chat.delete(int(c.conv))
    with pytest.raises(ServiceException) as exc:
        await c.chat.create(c.create)
    assert exc.value.error_code == Errors.CONVERSATION_NOT_EXISTS
    with pytest.raises(ServiceException):
        await c.chat.messages(query)
    with pytest.raises(ServiceException):
        await c.actions.turn(key(first))
    row = (await c.usage.page(usage_query())).items[0]
    assert row.state == row.meter == "unknown"


async def test_identity_and_denials(case):
    c = case
    turn, d = await propose(c)
    c.owner.account_id = "76"
    assert not (await c.chat.page(ConversationPageReqVO(page=1, page_size=20))).items
    for method, args, expected in [
        (c.actions.claim, d, Errors.ACTION_NOT_EXISTS),
        (c.actions.read, d.id, Errors.ACTION_NOT_EXISTS),
        (c.actions.turn, key(turn), Errors.TURN_NOT_EXISTS),
        (
            c.chat.messages,
            HistoryQueryReqVO(conversation_id=c.conv, page=1, page_size=10),
            Errors.CONVERSATION_NOT_EXISTS,
        ),
        (c.chat.begin, question(c), Errors.CONVERSATION_NOT_EXISTS),
        (c.chat.delete, int(c.conv), Errors.CONVERSATION_NOT_EXISTS),
    ]:
        with pytest.raises(ServiceException) as exc:
            await method(args)
        assert exc.value.error_code == expected
    c.owner.account_id = "75"
    c.owner.family_id = "login-again"
    with pytest.raises(ServiceException) as exc:
        await decide(c, d)
    assert exc.value.error_code == Errors.SESSION_CHANGED
    c.owner.family_id = "original"
    with pytest.raises(ServiceException) as exc:
        await decide(c, d.model_copy(update={"argument_hash": "f" * 64}))
    assert exc.value.error_code == Errors.ACTION_MISMATCH
    await c.actions.actions.update_by_condition({"argument_hash": "b" * 64}, AiActionDO.id == d.id)
    with pytest.raises(ServiceException) as exc:
        await decide(c, d.model_copy(update={"argument_hash": "b" * 64}))
    assert exc.value.error_code == Errors.ACTION_MISMATCH
    c.tools.execute_claimed.assert_not_awaited()


@pytest.mark.parametrize("change", ["readonly", "disabled", "policy", "permission", "route"])
@pytest.mark.parametrize("after_claim", [False, True])
async def test_revalidate(case, change, after_claim):
    c = case
    _, d = await propose(c)
    claim = await c.actions.claim(d) if after_claim else None
    if change in {"readonly", "disabled"}:
        limits = c.actions.models.load_limits
        limits.return_value = limits.return_value.model_copy(
            update={"mode": "read_only"} if change == "readonly" else {"enabled": False}
        )
    elif change == "policy":
        await c.chat.policies.update_by_condition(
            {"version": 2}, AiToolPolicyDO.scope_code == "admin"
        )
    elif change == "permission":
        c.actions.permissions.allowed_policies.return_value = set()
    elif change == "route":
        c.tools.revalidate.side_effect = ServiceException(Errors.TOOL_DISABLED)
    if after_claim:
        receipt = await c.actions.dispatch_once(claim)
        assert receipt.state == receipt.outcome == "not_executed"
        assert await decide(c, d) == receipt
    else:
        from framework.common.exception import BaseBusinessException

        with pytest.raises(BaseBusinessException):
            await decide(c, d)
        denied = d.model_copy(update={"decision": "reject"})
        assert (await decide(c, denied)).state == "rejected"
        assert (await decide(c, denied)).state == "rejected"
    c.tools.execute_claimed.assert_not_awaited()


async def test_lost_response_and_replay(case):
    c = case
    turn, d = await propose(c)

    async def committed_then_lost(claim, call):
        assert not c.db.in_transaction()
        assert (await c.actions.read(d.id)).state == "executing"
        await c.chat.models.update_by_condition({"name": "已经更新"}, AiModelDO.id == turn.model_id)
        raise ConnectionResetError("response lost")

    c.tools.execute_claimed.side_effect = committed_then_lost
    result = await decide(c, d)
    assert result.state == result.outcome == "unknown"
    assert result.error_code == Errors.RESULT_UNKNOWN.code
    assert (await c.chat.models.select_by_id(turn.model_id)).name == "已经更新"
    assert await decide(c, d) == result
    assert (await c.actions.turn(key(turn))).state == "unknown"
    assert c.tools.execute_claimed.await_count == 1
    await c.chat.begin(question(c))


async def test_stale_execution(case):
    c = case
    turn, d = await propose(c)
    claim = await c.actions.claim(d)
    assert (await decide(c, d)).state == "executing"
    with pytest.raises(ServiceException) as exc:
        await c.chat.delete(turn.conversation_id)
    assert exc.value.error_code == Errors.TURN_BUSY
    await c.actions.actions.update_by_condition(
        {"execute_until": await c.chat.now()}, AiActionDO.id == d.id
    )
    assert (await decide(c, d)).state == "unknown"
    assert (await c.actions.turn(key(turn))).state == "unknown"
    assert (await c.actions.actions.select_by_id(d.id)).state == "executing"
    turn2 = await c.chat.begin(question(c))
    assert "待核实" in turn2.history[-1].text
    assert (await c.actions.dispatch_once(claim)).state == "unknown"
    await c.chat.finish(turn2, "cancelled", None, None)
    await c.chat.delete(turn.conversation_id)
    row = await c.actions.actions.select_by_id(d.id)
    assert (row.state, row.decision) == ("unknown", "approve")
    for method, arg in [(c.actions.read, d.id), (c.actions.claim, d), (c.actions.turn, key(turn))]:
        with pytest.raises(ServiceException):
            await method(arg)
    c.tools.execute_claimed.assert_not_awaited()


def usage_query(**criteria):
    return UsageQueryReqVO(
        start_time="2000-01-01T00:00:00",
        end_time="2100-01-01T00:00:00",
        page=1,
        page_size=20,
        **criteria,
    )


async def test_stalled_delta_closes_provider_meters_and_releases_turn(case):
    models = case.actions.models
    models.load_limits.return_value = models.load_limits.return_value.model_copy(
        update={"turn_seconds": 10, "tool_seconds": 3}
    )
    turn = await case.chat.begin(question(case))
    closed = asyncio.Event()
    blocked = asyncio.Event()

    async def upstream(target, request):
        try:
            yield TextChunk(kind="text", text="第一段")
            await asyncio.Future()
        finally:
            closed.set()

    async def send(message):
        if message["type"] == "http.response.body" and b"event: delta" in message["body"]:
            blocked.set()
            await asyncio.Future()

    provider = SimpleNamespace(input_bytes=lambda target, request: 100, stream=upstream)
    handlers = SimpleNamespace(providers={"test": provider}, chain=AsyncMock())
    target = SimpleNamespace(protocol="test", context_tokens=8192, output_tokens=512)
    models.open_model = lambda current: nullcontext(target)
    case.tools.module_counts.return_value = ()
    dates = SimpleNamespace(now=lambda: datetime(2026, 1, 1), get_timezone_name=lambda: "UTC")
    engine = ToolCallingEngine(
        handlers,
        models,
        case.tools,
        case.actions,
        case.usage,
        dates,
        case.actions.receipts.translator,
    )
    async with asyncio.timeout(15):
        with pytest.raises(TimeoutError):
            await ChatStream(turn, engine, case.chat, case.actions.receipts.errors)(
                {}, asyncio.Future, send
            )
    assert blocked.is_set() and closed.is_set()
    (usage,) = (await case.usage.page(usage_query())).items
    assert (usage.state, usage.meter) == ("cancelled", "estimated")
    reply = await case.actions.turn(key(turn))
    assert (reply.state, reply.error_code) == ("failed", AiErrorCodes.TIMEOUT.code)
    assert not (await case.chat.begin(question(case))).history


async def test_metering_by_scope(case):
    c = case
    for owner in ("75", "76"):
        c.owner.account_id = owner
        c.conv = str(await c.chat.create(c.create))
        turn = await c.chat.begin(question(c))
        for step, (meter, counts) in enumerate(
            [("actual", (0, 4)), ("estimated", (7, 2)), ("unknown", (None, None))], 1
        ):
            await c.usage.started(turn, step)
            await c.usage.finished(
                turn,
                step,
                Usage(
                    state="failed" if meter == "unknown" else "completed",
                    meter=meter,
                    input_tokens=counts[0],
                    output_tokens=counts[1],
                    elapsed_ms=2,
                    error_code=None,
                ),
            )
        await c.chat.finish(turn, "failed", None, 123)
        await c.chat.delete(int(c.conv))
    assert (await c.usage.summary(usage_query())).calls == 6
    c.scope.grant = DataGrant(user_ids=frozenset({"76"}))
    stats = await c.usage.summary(usage_query())
    detail = await c.usage.page(usage_query())
    assert stats.calls == detail.total == 3
    assert stats.failed == stats.unknown_calls == stats.estimated_calls == stats.actual_calls == 1
    assert {r.user_id for r in detail.items} == {"76"}
    assert detail.items[0].input_tokens is None and detail.items[0].output_tokens is None
    assert detail.items[-1].input_tokens == 0
    assert (
        stats.actual_input,
        stats.actual_output,
        stats.estimated_input,
        stats.estimated_output,
    ) == (0, 4, 7, 2)
    for filters in ({"user_id": "75"}, {"model_id": "1"}):
        assert (await c.usage.page(usage_query(**filters))).total == 0
        assert (await c.usage.summary(usage_query(**filters))).calls == 0
    start = detail.items[-1].create_time.replace(microsecond=0)
    outside = usage_query().model_copy(update={"end_time": start})
    inside = usage_query().model_copy(update={"start_time": start})
    for query, count in [(inside, 3), (outside, 0)]:
        assert (await c.usage.page(query)).total == (await c.usage.summary(query)).calls == count


@pytest.mark.parametrize("other", ["approve", "reject", "delete", "expire"])
async def test_two_connections(case, monkeypatch, other):
    c = case
    clock = c.chat.now
    if other == "expire":

        async def earlier():
            return await clock() - timedelta(seconds=28)

        monkeypatch.setattr(c.chat, "now", earlier)
    turn, d = await propose(c)
    monkeypatch.setattr(c.chat, "now", clock)
    lock = c.chat.conversations.select_owned_for_update
    ids = set()
    barrier = asyncio.Barrier(2)

    async def concurrent_lock(*args):
        if len(ids) < 2:
            async with c.db.read_session(force_primary=True) as conn:
                ids.add(await conn.scalar(select(func.connection_id())))
            await asyncio.wait_for(barrier.wait(), timeout=5)
        return await lock(*args)

    monkeypatch.setattr(c.chat.conversations, "select_owned_for_update", concurrent_lock)

    if other == "expire":
        expires = (await c.actions.read(d.id)).expires_at

        async def during_validation(call):
            while await clock() < expires:
                await asyncio.sleep(0.05)

        c.tools.revalidate.side_effect = during_validation

    if other == "delete":
        deleted = asyncio.Event()

        async def wait_for_delete(claim, call):
            await deleted.wait()
            return c.tools.execute_claimed.return_value

        c.tools.execute_claimed.side_effect = wait_for_delete

    async def other_request():
        if other == "delete":
            try:
                return await c.chat.delete(turn.conversation_id)
            finally:
                deleted.set()
        if other == "expire":
            return await c.chat.begin(question(c))
        return await decide(c, d.model_copy(update={"decision": other}))

    async with asyncio.timeout(10):
        results = await asyncio.gather(decide(c, d), other_request(), return_exceptions=True)
    assert len(ids) == 2
    if other == "approve":
        assert {r.state for r in results} <= {"executing", "succeeded"}
        assert (await c.actions.read(d.id)).state == "succeeded"
        assert c.tools.execute_claimed.await_count == 1
    elif other == "reject":
        (error,) = [r for r in results if isinstance(r, ServiceException)]
        assert error.error_code == Errors.ACTION_DECIDED
        final = await c.actions.read(d.id)
        assert final.state in {"succeeded", "rejected"}
        assert c.tools.execute_claimed.await_count == int(final.state == "succeeded")
    elif other == "delete":
        assert results[0].state == "succeeded"
        assert isinstance(results[1], ServiceException)
        assert results[1].error_code in (Errors.DELETE_PENDING, Errors.TURN_BUSY)
        assert c.tools.execute_claimed.await_count == 1
    else:
        assert results[0].error_code == Errors.ACTION_EXPIRED
        if isinstance(results[1], ServiceException):
            assert results[1].error_code == Errors.TURN_BUSY
            await c.chat.begin(question(c))
        else:
            assert isinstance(results[1], Turn)
        assert (await c.actions.read(d.id)).state == "expired"
        assert (await c.actions.turn(key(turn))).state == "completed"
        c.tools.execute_claimed.assert_not_awaited()


async def test_cancel_during_dispatch(case):
    c = case
    turn, d = await propose(c)
    sent = asyncio.Event()

    async def partial(claim, call):
        sent.set()
        await asyncio.Future()

    c.tools.execute_claimed.side_effect = partial
    task = asyncio.create_task(decide(c, d))
    await asyncio.wait_for(sent.wait(), 3)
    task.cancel()
    with pytest.raises(asyncio.CancelledError):
        await task
    assert (await decide(c, d)).state == "unknown"
    assert (await c.actions.turn(key(turn))).state == "unknown"
    assert c.tools.execute_claimed.await_count == 1


async def test_auth_changes_before_transport(case):
    c = case
    turn = await c.chat.begin(question(c))
    await c.chat.policies.update_by_condition({"version": 2}, AiToolPolicyDO.scope_code == "admin")
    with pytest.raises(ServiceException) as exc:
        await c.usage.started(turn, 1)
    assert exc.value.error_code == Errors.SESSION_CHANGED
    assert (await c.usage.summary(usage_query())).calls == 0
    await c.chat.finish(turn, "failed", None, Errors.SESSION_CHANGED.code)
    turn = await c.chat.begin(question(c))
    c.owner.authorization_revision = "v2"
    with pytest.raises(ServiceException) as exc:
        await c.usage.started(turn, 1)
    assert exc.value.error_code == Errors.SESSION_CHANGED
    assert (await c.usage.summary(usage_query())).calls == 0


async def test_creation_race_and_busy(case):
    c = case
    req = c.create.model_copy(update={"request_id": uuid4().hex})
    ids = await asyncio.gather(c.chat.create(req), c.chat.create(req))
    assert ids[0] == ids[1]
    req = question(c)
    results = await asyncio.gather(c.chat.begin(req), c.chat.begin(req), return_exceptions=True)
    (error,) = [r for r in results if isinstance(r, ServiceException)]
    assert error.error_code == Errors.REQUEST_EXISTS
    assert (
        await c.chat.messages(HistoryQueryReqVO(conversation_id=c.conv, page=1, page_size=5))
    ).total == 2


@pytest.mark.parametrize(
    ("outcome", "state", "message"),
    [
        (TransactionOutcome.NOT_EXECUTED, "not_executed", "failed"),
        (TransactionOutcome.ROLLED_BACK, "rolled_back", "failed"),
        (TransactionOutcome.COMMITTED, "succeeded", "completed"),
        (TransactionOutcome.UNKNOWN, "unknown", "unknown"),
        (None, "unknown", "unknown"),
    ],
)
async def test_transaction_evidence(case, outcome, state, message):
    turn, d = await propose(case)
    case.tools.execute_claimed.side_effect = (
        ServiceException(Errors.MODEL_DISABLED, context={"target_request_id": "a" * 32})
        if outcome is None
        else DatabaseException().set_outcome(outcome)
    )
    receipt = await decide(case, d)
    assert receipt.state == state
    assert receipt.outcome == ("unknown" if outcome is None else outcome.value)
    assert receipt.error_code is not None
    if outcome is None:
        assert receipt.target_request_id == "a" * 32
    assert await decide(case, d) == receipt
    assert (await case.actions.turn(key(turn))).state == message
    history = (await case.chat.begin(question(case))).history
    expected = {
        "succeeded": "成功",
        "not_executed": "未执行",
        "rolled_back": "已回滚",
        "unknown": "待核实",
    }
    assert expected[state] in history[-1].text
    case.tools.execute_claimed.assert_awaited_once()


async def test_receipt_write_failure(case, monkeypatch):
    turn, d = await propose(case)
    mapper = case.actions.actions
    update = mapper.update_by_condition

    async def fail_receipt(values, *conditions):
        if "target_request_id" in values:
            raise DatabaseException()
        return await update(values, *conditions)

    monkeypatch.setattr(mapper, "update_by_condition", fail_receipt)
    result = await decide(case, d)
    assert result.state == "executing"
    assert await decide(case, d) == result
    await update({"execute_until": await case.chat.now()}, AiActionDO.id == d.id)
    view = await case.actions.turn(key(turn))
    assert view.state == view.action.state == "unknown"
    assert (await decide(case, d)).state == "unknown"
    await case.chat.begin(question(case))
    assert (await mapper.select_by_id(d.id)).state == "unknown"
    case.tools.execute_claimed.assert_awaited_once()


async def test_route_input_rejected(case):
    turn, d = await propose(case)
    case.tools.execute_claimed.side_effect = ServiceException(
        GlobalErrorCodeConstants.VALIDATION_ERROR
    )
    receipt = await decide(case, d)
    assert receipt.state == receipt.outcome == "not_executed"
    assert receipt.error_code == GlobalErrorCodeConstants.VALIDATION_ERROR.code
    assert (await case.actions.turn(key(turn))).state == "failed"
    assert await decide(case, d) == receipt
    case.tools.execute_claimed.assert_awaited_once()


async def test_business_refusal_is_terminal(case):
    from module_product.definitions.constants.error_code_constants import (
        ErrorCodeConstants as ProductErrors,
    )

    turn, decision = await propose(case)
    case.tools.execute_claimed.side_effect = ServiceException(
        ProductErrors.NAME_EXISTS,
        context={"target_request_id": "e" * 32, "public_message": "名称已存在，请修改名称"},
    )
    receipt = await decide(case, decision)
    assert receipt.state == receipt.outcome == "failed"
    assert receipt.error_message == "名称已存在，请修改名称"
    assert receipt.target_request_id == "e" * 32
    assert receipt.error_code == ProductErrors.NAME_EXISTS.code
    assert await decide(case, decision) == receipt
    case.tools.execute_claimed.assert_awaited_once()
    view = await case.actions.turn(key(turn))
    assert view.state == "failed"
    assert view.action.to_response()["errorMessage"] == receipt.error_message
    assert view.action.to_response()["errorText"] == receipt.error_text
    assert "名称" in receipt.error_text
    history = (await case.chat.begin(question(case))).history
    assert [msg.role for msg in history] == ["user", "assistant"]
    assert history[0].text == turn.text
    assert "结果：失败" in history[1].text and receipt.error_message in history[1].text
    assert receipt.target_request_id not in history[1].text


def test_amount_and_null_business_text(preview_case):
    builder, call, row = preview_case
    key = "PUT /admin-api/bpm/rule/update"
    call = preview_command(
        call, row, key, id="7", thresholdFen=1680000, remark=None, name=None, source="推荐"
    )
    reads = (
        read(
            "bpm/rule/get",
            {"id": "7", "thresholdFen": -5, "remark": "有备注", "name": None, "source": None},
        ),
    )
    saved = builder.with_snapshot(call, reads)
    fields = {p.field: p for p in round_trip(builder, row, saved).preview}
    amount = fields["body.thresholdFen"]
    assert (amount.current_text, amount.value_text) == ("-0.05 元", "16,800.00 元")
    assert "分" not in amount.label and "Fen" not in amount.label
    assert fields["body.name"].current_text == fields["body.name"].value_text == "未填写"
    assert fields["body.remark"].value_text == "清空"
    assert fields["body.source"].current_text == "未填写"
    connection = HTTPConnection({"type": "http", "headers": [(b"accept-language", b"en-US")]})
    with RequestContext.bind(connection, uuid4().hex, "127.0.0.1"):
        amount = builder.proposal(row, saved).preview[1]
        assert (amount.current_text, amount.value_text) == ("CNY -0.05", "CNY 16,800.00")


def test_technical_parameters_and_lists(preview_case):
    builder, call, row = preview_case
    technical = "authorizationRevision credentialRevision expectedVersion leaseVersion orderVersion payVersion payRefundVersion refundVersion ruleVersion version id requestId requestKey".split()
    call = preview_command(
        call,
        row,
        "PUT /admin-api/system/user/update",
        **dict.fromkeys(technical, None),
        postIds=list(range(1, 22)),
    )
    saved = builder.with_snapshot(call, ())
    fields = round_trip(builder, row, saved).preview
    assert [p.field for p in fields] == ["body." + k for k in technical + ["postIds"]]
    assert all(p.technical for p in fields[:-1]) and not fields[-1].technical
    assert "共 21 项" in fields[-1].value_text and len(fields[-1].references) == 21


def test_render_free_json_without_leaking_into_history(preview_case):
    builder, call, row = preview_case
    call = preview_command(
        call,
        row,
        "PUT /admin-api/member/segment/update",
        id="7",
        ruleExpression={"conditions": [{"value": "仅限批准人"}]},
    )
    saved = builder.with_snapshot(call, ())
    field = round_trip(builder, row, saved).preview[-1]
    assert json.loads(field.value_text) == json.loads(field.value) and "\n" in field.value_text
    assert "仅限批准人" not in builder.history(row, datetime(2026, 1, 1))


@pytest.mark.parametrize("current,expected", [(1, True), (0, False)])
def test_same_business_update_only(preview_case, current, expected):
    builder, call, row = preview_case
    for action in ("update", "update-status", "create", "delete"):
        operation = "PUT /admin-api/product/brand/" + action
        update = preview_command(call, row, operation, id="7", version=3, status=1)
        saved = builder.with_snapshot(
            update, (read("product/brand/page", {"id": 7, "status": current}),)
        )
        assert builder.unchanged_update(saved) == (action == "update" and expected)
        assert not builder.unchanged_update(builder.with_snapshot(update, ()))


@pytest.fixture
def member_queries(case):
    from module_ai.controller.admin.tool.vo.grant_req_vo import GrantReqVO
    from module_ai.service.tool.tool_service_impl import ToolServiceImpl

    tools = ToolServiceImpl()
    tools.models = case.actions.models
    write = "PUT /admin-api/member/user/update-point"
    queries = {
        "GET /admin-api/member/user/get": "获得会员用户详情",
        "GET /admin-api/member/user/page": "获得会员用户分页",
        "GET /admin-api/member/user/simple-list-by-ids": "按编号批量获得会员精简信息",
        "GET /admin-api/member/user/simple-page": "获得会员用户精简分页",
    }
    details = {
        key: SimpleNamespace(
            effect="write" if key == write else "read",
            advice="optional",
            definition_hash="a" * 64,
            selectable_fields=["id"],
            summary=name,
        )
        for key, name in {write: "更新会员用户积分", **queries}.items()
    }
    catalog = SimpleNamespace(
        details=details,
        policies={key: SimpleNamespace(requires_identity=True) for key in details},
        spec=lambda detail: detail,
    )
    tools._catalog = lambda: catalog
    case.tools.open_summaries.side_effect = tools.open_summaries

    def configure(*, opened=True, permitted=True):
        grants = [
            GrantReqVO(route_key=key, definition_hash="a" * 64, result_fields=["id"])
            for key in reversed(details)
            if key == write or opened
        ]
        policy = SimpleNamespace(
            version=1, grants_json=tools._grants.dump_json(grants, by_alias=True)
        )
        tools.policies = SimpleNamespace(select_admin=AsyncMock(return_value=policy))
        allowed = {write, "confirm"}
        if permitted:
            allowed.update(queries)
        tools.security = SimpleNamespace(allowed_policies=AsyncMock(return_value=allowed))

    return configure


async def test_unread_target_point_record_is_not_a_member(case, member_queries):
    member_queries()
    turn = await case.chat.begin(question(case, "给渡山加 100 积分"))
    call = preview_command(
        command(),
        SimpleNamespace(),
        "PUT /admin-api/member/user/update-point",
        id="7",
        changePoint=100,
    )
    ledger = read(
        "member/point/record/page",
        {"items": [{"id": "7", "userId": "7", "nickname": "渡山"}]},
    )
    for reads in ((), (ledger,)):
        with pytest.raises(ServiceException) as error:
            await case.actions.save(turn, call, reads)
        assert error.value.error_code == AiErrorCodes.UNREAD_TARGET
        assert error.value.format_args == [
            "获得会员用户详情、获得会员用户分页、按编号批量获得会员精简信息"
        ]
        assert (await case.actions.turn(key(turn))).action is None

    case.tools.open_summaries.reset_mock()
    member = read("member/user/get", {"id": 7, "nickname": "渡山"})
    proposal = await case.actions.save(turn, call, (ledger, member))
    assert proposal.targets[0].name == "渡山"
    case.tools.open_summaries.assert_not_awaited()


@pytest.mark.parametrize(("opened", "permitted"), [(False, True), (True, False)])
async def test_unread_target_without_available_lookup(case, member_queries, opened, permitted):
    member_queries(opened=opened, permitted=permitted)
    turn = await case.chat.begin(question(case, "给渡山加 100 积分"))
    call = preview_command(
        command(),
        SimpleNamespace(),
        "PUT /admin-api/member/user/update-point",
        id="7",
        changePoint=100,
    )
    proposal = await case.actions.save(turn, call, ())
    case.tools.open_summaries.assert_awaited_once()
    assert proposal.targets[0].name is None
    assert (await case.actions.turn(key(turn))).action.id == str(proposal.id)


async def test_unread_target_requires_every_id(case):
    case.tools.open_summaries.return_value = ("获得员工用户分页列表",)
    turn = await case.chat.begin(question(case, "删除两名员工"))
    call = preview_command(
        command(), SimpleNamespace(), "DELETE /admin-api/system/user/delete-list", ids=["7", "8"]
    )
    page = read("system/user/page", {"items": [{"id": "7", "nickname": "渡山助理"}]})
    with pytest.raises(ServiceException) as error:
        await case.actions.save(turn, call, (page,))
    assert error.value.error_code == AiErrorCodes.UNREAD_TARGET
    assert (await case.actions.turn(key(turn))).action is None

    detail = read("system/user/get", {"id": "8"})
    proposal = await case.actions.save(turn, call, (page, detail))
    assert [target.name for target in proposal.targets] == ["渡山助理", None]


async def test_unread_target_allows_contact_without_read_route(case):
    turn = await case.chat.begin(question(case, "修改联系人姓名和联系方式"))
    call = preview_command(
        command(),
        SimpleNamespace(),
        "PUT /admin-api/crm/contact/update",
        id="7",
        customerId="8",
        version=1,
        name="渡山三号",
        contactMethod="电话联系",
    )
    assert (await case.actions.save(turn, call, ())).id


async def test_no_change_saves_no_action(case):
    turn = await case.chat.begin(question(case))
    call = command()
    with pytest.raises(ServiceException) as exc:
        await case.actions.save(turn, call, (read("product/brand/page", call.normalized.body),))
    assert exc.value.error_code == AiErrorCodes.NO_CHANGES
    assert (await case.actions.turn(key(turn))).action is None


def test_announcement_title_change_keeps_local_publish_time(preview_case):
    from module_system.controller.admin.announcement.vo.announcement_save_req_vo import (
        AnnouncementSaveReqVO,
    )

    builder, call, row = preview_case
    call = preview_command(
        call,
        row,
        "PUT /admin-api/system/announcement/update",
        id="7",
        title="新标题",
        publishTime="2026-12-23T08:52:05",
        visibleScope=0,
    )
    call.spec.input_schema["properties"]["body"] = AnnouncementSaveReqVO.model_json_schema(
        by_alias=True
    )
    saved = builder.with_snapshot(
        call,
        (
            read(
                "system/announcement/get",
                {
                    "id": "7",
                    "title": "旧标题",
                    "publishTime": "2026-12-23 16:52:05",
                    "visibleScope": 0,
                },
            ),
        ),
    )
    fields = {f.field: f for f in round_trip(builder, row, saved).preview}
    assert not fields["body.title"].unchanged
    stamp = fields["body.publishTime"]
    assert stamp.unchanged and stamp.current_text == stamp.value_text == "2026-12-23 16:52:05"
    assert fields["body.visibleScope"].value_text == "全部"
    assert saved.normalized.body["publishTime"] == "2026-12-23T08:52:05"


@pytest.mark.parametrize("price", [19900, 16900])
def test_sku_business_preview_matches_submitted_keys(preview_case, price):
    from module_product.controller.admin.vo.spu_update_req_vo import SpuUpdateReqVO

    builder, call, row = preview_case
    specs = [{"propertyId": "81", "valueId": "82"}]
    sku = {"id": "22", "specs": specs, "stock": 999, "priceFen": price}
    call = preview_command(
        call,
        row,
        "PUT /admin-api/product/spu/update",
        id="7",
        skus=[sku],
        fulfillmentType="EXPRESS",
    )
    schema = SpuUpdateReqVO.model_json_schema(by_alias=True)
    call.spec.input_schema["$defs"] = schema.pop("$defs")
    call.spec.input_schema["properties"]["body"] = schema
    old = {
        **sku,
        "priceFen": 16900,
        "reservedStock": 4,
        "specs": [dict(specs[0], propertyName="版本", valueName="标准版")],
    }
    saved = builder.with_snapshot(call, (read("product/spu/get", {"id": 7, "skus": [old]}),))
    field, fulfillment = round_trip(builder, row, saved).preview[-2:]
    assert field.current_text is None
    assert field.value_text == (
        "标准版：价格 169.00 元 → 199.00 元" if price == 19900 else "其余 1 项没有变化"
    )
    assert field.unchanged == (price == 16900)
    assert "快递" in fulfillment.value_text
    assert "标准版" not in builder.history(row, datetime(2026, 1, 1))


def test_two_skus_only_one_new_price(preview_case):
    from module_product.controller.admin.vo.spu_update_req_vo import SpuUpdateReqVO

    builder, call, row = preview_case
    old = [
        {"id": "22", "priceFen": 16900, "reservedStock": 3, "name": "录播课"},
        {"id": "23", "priceFen": 23900, "reservedStock": 7, "name": "现场课"},
    ]
    updated = [{"id": "22", "priceFen": 19900}, {"id": "23", "priceFen": 23900}]
    call = preview_command(
        call, row, "PUT /admin-api/product/spu/update", id="7", skus=updated[::-1], imageUrls=[]
    )
    schema = SpuUpdateReqVO.model_json_schema(by_alias=True)
    call.spec.input_schema["$defs"] = schema.pop("$defs")
    call.spec.input_schema["properties"]["body"] = schema
    saved = builder.with_snapshot(
        call, (read("product/spu/get", {"id": 7, "skus": old, "imageUrls": []}),)
    )
    field, images = round_trip(builder, row, saved).preview[-2:]
    assert field.current_text is None
    assert field.value_text == "录播课：价格 169.00 元 → 199.00 元\n其余 1 项没有变化"
    assert "reservedStock" not in saved.model_dump_json()
    connection = HTTPConnection({"type": "http", "headers": [(b"accept-language", b"en-US")]})
    with RequestContext.bind(connection, uuid4().hex, "127.0.0.1"):
        english = builder.proposal(row, saved).preview[-2]
        assert "录播课: Price CNY 169.00 → CNY 199.00" in english.value_text
        assert "unchanged" in english.value_text
    assert images.value_text == "无" and images.unchanged


def test_added_removed_and_unread_skus(preview_case):
    from module_product.controller.admin.vo.spu_update_req_vo import SpuUpdateReqVO

    builder, base, row = preview_case
    call = preview_command(
        base,
        row,
        "PUT /admin-api/product/spu/update",
        id="7",
        skus=[{"id": None, "priceFen": 12900, "stock": 17}],
    )
    schema = SpuUpdateReqVO.model_json_schema(by_alias=True)
    call.spec.input_schema["$defs"] = schema.pop("$defs")
    call.spec.input_schema["properties"]["body"] = schema
    record = read(
        "product/spu/get", {"id": "7", "skus": [{"id": "12", "name": "旧版", "priceFen": 3300}]}
    )
    field = round_trip(builder, row, builder.with_snapshot(call, (record,))).preview[-1]
    assert field.current_text is None
    assert field.value_text.splitlines() == ["新增：价格 129.00 元；库存 17", "删除：旧版"]
    partial = record.model_copy(update={"omitted": ("skus",)})
    field = round_trip(builder, row, builder.with_snapshot(call, (partial,))).preview[-1]
    assert field.current_text == "AI 没有读到原来的内容"
    assert field.value_text == "第 1 项：价格 129.00 元；库存 17"
    assert "旧版" not in field.value_text


def test_unread_values_never_look_unchanged(preview_case):
    builder, base, row = preview_case
    call = preview_command(
        base, row, "PUT /admin-api/product/brand/update", id="7", name="保留", logoUrl=None
    )
    source = read("product/brand/page", {"items": [{"id": "7", "name": "保留"}]})
    saved = builder.with_snapshot(call, (source,))
    assert not builder.unchanged_update(saved)
    field = round_trip(builder, row, saved).preview[-1]
    assert field.current_text == "AI 没有读到原来的内容" and not field.unchanged
    connection = HTTPConnection({"type": "http", "headers": [(b"accept-language", b"en-US")]})
    with RequestContext.bind(connection, uuid4().hex, "127.0.0.1"):
        assert (
            builder.proposal(row, saved).preview[-1].current_text
            == "The assistant couldn't read the current value"
        )
    # 即使没有匹配到整条记录，也不能把员工给出的新名称显示成没有原值。
    replacement = preview_command(
        base, row, "PUT /admin-api/product/brand/update", id="7", name="新品牌"
    )
    no_read = builder.with_snapshot(replacement, ())
    assert builder.unread_overwrites(no_read) == ("", "")
    assert builder.proposal(row, no_read).preview[-1].current_text == "AI 没有读到原来的内容"
    complete = read("product/brand/page", {"items": [{"id": "7", "name": "保留", "logoUrl": None}]})
    assert builder.unchanged_update(builder.with_snapshot(call, (source, complete)))
    cut = complete.model_copy(update={"omitted": ("items[].name",)})
    assert not builder.unchanged_update(builder.with_snapshot(call, (complete, cut)))


def test_incomplete_nested_list_never_suppresses_update(preview_case):
    builder, base, row = preview_case
    skus = [{"id": str(i), "priceFen": 100} for i in range(1, 21)]
    call = preview_command(base, row, "PUT /admin-api/product/spu/update", id="7", skus=skus)
    source = read("product/spu/get", {"id": "7", "skus": skus})
    for path in ("skus", "skus[].specs"):
        saved = builder.with_snapshot(call, (source.model_copy(update={"omitted": (path,)}),))
        field = round_trip(builder, row, saved).preview[-1]
        assert field.current_text == "AI 没有读到原来的内容" and not field.unchanged
        assert not builder.unchanged_update(saved)


def test_point_delta_cannot_be_compared_with_the_balance(preview_case):
    builder, base, row = preview_case
    call = preview_command(
        base,
        row,
        "PUT /admin-api/member/user/update-point",
        id="7",
        changePoint=100,
        bizId="point-1",
    )
    record = read("member/user/get", {"id": "7", "nickname": "渡山", "point": 365})
    change, key = round_trip(builder, row, builder.with_snapshot(call, (record,))).preview[-2:]
    assert (change.label, change.value, change.current_text) == ("变动积分", "100", None)
    assert key.technical and not change.technical


@pytest.mark.parametrize(
    "desc,label",
    [
        ("编号；新增时不传", "编号"),
        ("变动积分，正数为增加，负数为减少，不能为 0", "变动积分"),
        ("监控超时时间（毫秒，为空表示关闭监控）", "监控超时时间（毫秒）"),
        ("处理状态（1-已处理，2-已忽略）", "处理状态"),
        ("金额（单位：分）", "金额"),
    ],
)
def test_concise_field_labels(preview_case, desc, label):
    from module_ai.framework.tool.field_values import FieldValues

    builder, _, _ = preview_case
    assert (
        FieldValues.label(builder.translator.catalog, "zh-CN", "amountFen", {"description": desc})
        == label
    )


def test_partially_authorized_sku_cannot_be_compared(preview_case):
    from module_product.controller.admin.vo.spu_update_req_vo import SpuUpdateReqVO

    builder, base, row = preview_case
    call = preview_command(
        base,
        row,
        "PUT /admin-api/product/spu/update",
        id="7",
        skus=[{"id": "22", "priceFen": 12900}],
    )
    schema = SpuUpdateReqVO.model_json_schema(by_alias=True)
    call.spec.input_schema["$defs"] = schema.pop("$defs")
    call.spec.input_schema["properties"]["body"] = schema
    for partial in ({"id": "22"}, {"priceFen": 9900}):
        record = read("product/spu/get", {"id": "7", "skus": [partial]})
        field = round_trip(builder, row, builder.with_snapshot(call, (record,))).preview[-1]
        assert field.current_text == "AI 没有读到原来的内容" and not field.unchanged
        assert field.value_text == "第 1 项：价格 129.00 元"


def test_refund_names_the_payment_record(preview_case):
    builder, base, row = preview_case
    call = preview_command(base, row, "POST /admin-api/pay/refund/create", orderId="7")
    saved = builder.with_snapshot(call, ())
    field = round_trip(builder, row, saved).preview[0]
    assert field.label == "支付单"
    connection = HTTPConnection({"type": "http", "headers": [(b"accept-language", b"en-US")]})
    with RequestContext.bind(connection, uuid4().hex, "127.0.0.1"):
        assert builder.proposal(row, saved).preview[0].label == "Payment record"


def test_public_images_use_the_same_list_format(preview_case):
    builder, base, row = preview_case
    call = preview_command(
        base, row, "PUT /admin-api/product/spu/update", id="7", imageUrls=["new.png", "other.png"]
    )
    source = read("product/spu/get", {"id": "7", "imageUrls": ["a.png", "b.png"]})
    field = round_trip(builder, row, builder.with_snapshot(call, (source,))).preview[-1]
    assert field.current_text == "a.png、b.png"
    assert field.value_text == "new.png、other.png" and not field.unchanged


def test_private_shipping_fields_are_unread_even_outside_update(preview_case):
    builder, base, row = preview_case
    call = preview_command(
        base, row, "POST /admin-api/trade/order/ship", id="7", trackingNo="SF1234"
    )
    source = read("trade/order/get", {"id": "7", "orderNo": "DS0007"})
    field = round_trip(builder, row, builder.with_snapshot(call, (source,))).preview[-1]
    assert field.current_text == "AI 没有读到原来的内容" and not field.unchanged


def test_removing_all_named_values_shows_each_deletion(preview_case):
    from module_product.controller.admin.vo.spu_update_req_vo import SpuUpdateReqVO

    builder, base, row = preview_case
    call = preview_command(base, row, "PUT /admin-api/product/spu/update", id="7", skus=[])
    schema = SpuUpdateReqVO.model_json_schema(by_alias=True)
    call.spec.input_schema["$defs"] = schema.pop("$defs")
    call.spec.input_schema["properties"]["body"] = schema
    record = read(
        "product/spu/get",
        {"id": "7", "skus": [{"id": "12", "name": "旧版"}, {"id": "13", "name": "标准版"}]},
    )
    field = round_trip(builder, row, builder.with_snapshot(call, (record,))).preview[-1]
    assert field.current_text is None and not field.unchanged
    assert field.value_text.splitlines() == ["删除：旧版", "删除：标准版"]


def receivable_call():
    return preview_command(
        command(),
        SimpleNamespace(),
        "POST /admin-api/crm/receivable/create",
        customerId="8675309",
        entryNo="XH-2026-1205",
        title="AI 协作二期",
        amountFen=1680000,
        dueDate="2026-12-30",
    )


async def test_missing_receivable_number_never_creates_action(case):
    turn = await case.chat.begin(
        question(
            case,
            "给客户青屿建筑设计登记一笔应收款，标题是 AI 协作二期，金额 16800 元，12 月 30 日到期",
        )
    )
    with pytest.raises(ServiceException) as rejected:
        await case.actions.save(turn, receivable_call(), ())
    exc = rejected.value
    assert exc.error_code == AiErrorCodes.UNVERIFIED_VALUE
    assert exc.format_args == ["应收单号"]
    assert "XH-2026-1205" not in str(exc) + repr(exc.context) + repr(exc.field_errors)
    assert (await case.actions.turn(key(turn))).action is None
    case.actions.tools.revalidate.assert_not_awaited()


@pytest.mark.parametrize(
    "source",
    ["XH-2026-1205", "xh 2026 1205", "ＸＨ＿２０２６－１２０５", "user", "assistant", "read"],
)
async def test_supplied_receivable_number_is_accepted(case, source):
    earlier = source in ("user", "assistant")
    turn = await case.chat.begin(question(case, "继续" if earlier else source))
    if earlier:
        turn = turn.model_copy(
            update={
                "history": tuple(
                    HistoryMessage(role=role, text="单号 XH20261205" if role == source else "好的")
                    for role in ("user", "assistant")
                )
            }
        )
    reads = (
        ()
        if source != "read"
        else (read("crm/receivable/page", {"items": [{"entryNo": "xh_2026_1205"}]}),)
    )
    proposal = await case.actions.save(turn, receivable_call(), reads)
    assert (await case.actions.turn(key(turn))).action.id == str(proposal.id)


async def test_nested_codes_are_rejected_in_one_safe_message(case):
    call = preview_command(
        command(),
        SimpleNamespace(),
        "PUT /admin-api/product/spu/update",
        id="7",
        skus=[{"barcode": "UNSEEN-1234"}, {"barcode": "UNSEEN-5678"}],
        imageUrls=["BANNER-2026"],
        remark={"inferred-key-123": "GUESS-9876"},
    )
    call.spec.input_schema["properties"]["body"]["properties"].update(
        skus={"type": "array", "items": {"$ref": "#/$defs/Sku"}},
        imageUrls={"type": "array", "items": {"type": "string"}},
    )
    call.spec.input_schema["$defs"] = {
        "Sku": {
            "type": "object",
            "properties": {"barcode": {"anyOf": [{"type": "string"}, {"type": "null"}]}},
        }
    }
    turn = await case.chat.begin(question(case))
    original = read(
        "product/spu/get",
        {"id": "7", "skus": [], "imageUrls": [], "remark": {"inferred-key-123": "旧值"}},
    )
    with pytest.raises(ServiceException) as caught:
        await case.actions.save(turn, call, (original,))
    exc = caught.value
    assert exc.error_code == AiErrorCodes.UNVERIFIED_VALUE
    assert exc.format_args == ["条码、商品图片、备注"]
    assert all(
        s not in str(exc) + repr(exc.format_args)
        for s in ("UNSEEN", "BANNER", "inferred-key", "GUESS")
    )
    assert (await case.actions.turn(key(turn))).action is None


async def test_string_rules_and_formatted_phone(case):
    values = dict(
        id="83001",
        version=3,
        requestId="F0123456",
        bizId="BIZ-20261223",
        userId="EMP12345",
        roleIds=["ROLE12345", "ROLE123456"],
        mobile="13800138000",
        color="#123456",
        icon="mdi:icon1234",
        url="https://example.org/1234",
        birthday="2026-12-30",
        month="2026-12",
        stamp="18:30:00",
        amount="-129.10",
        name="软件1299",
        title="Code 2026",
        code="A12",
        remark="ABCD",
        tag="TYPE1",
        kind="KIND2",
        mode="demo1234",
        token="REF-1234",
        key="DST-7777",
        extra={"id": "883319", "orderId": "102374"},
        pair=["FIRST-1234", "SECOND-5678"],
    )
    call = preview_command(
        command(), SimpleNamespace(), "PUT /admin-api/product/brand/update", **values
    )
    props = call.spec.input_schema["properties"]["body"]["properties"]
    props.update(
        pair={"prefixItems": [{"enum": ["FIRST-1234"]}, {"format": "uuid"}]},
        tag={"enum": ["TYPE1"]},
        kind={"const": "KIND2"},
        mode={"anyOf": [{"type": "string"}, {"type": "null"}], "default": "demo1234"},
        token={"format": "uuid"},
        key={"$ref": "#/$defs/Choice"},
    )
    call.spec.input_schema["$defs"] = {"Choice": {"type": "string", "enum": ["DST-7777"]}}
    turn = await case.chat.begin(question(case, "电话是 138 0013 8000"))
    original = read(
        "product/brand/page",
        {
            "items": [
                {"id": "83001", "roleIds": [], "pair": [], "extra": {"id": "1", "orderId": "2"}}
            ]
        },
    )
    proposal = await case.actions.save(turn, call, (original,))
    assert (await case.actions.turn(key(turn))).action.id == str(proposal.id)


async def test_resubmission_uses_only_read_data_and_employee_words(case):
    turn = await case.chat.begin(question(case, "调高排序"))
    source = {
        "id": "83001",
        "name": "Brand1234",
        "sort": 1,
        "logoUrl": None,
        "status": 1,
        "version": 3,
    }
    call = preview_command(
        command(), SimpleNamespace(), "PUT /admin-api/product/brand/update", **dict(source, sort=5)
    )
    proposal = await case.actions.save(
        turn, call, (read("product/brand/page", {"items": [source]}),)
    )
    assert (await case.actions.turn(key(turn))).action.id == str(proposal.id)


@pytest.mark.parametrize(
    "language,expected",
    [("zh-CN", "公告保存仅允许草稿状态"), ("en-US", "Only drafts can be saved.")],
)
async def test_published_announcement_status_reaches_model_in_ui_language(case, language, expected):
    from fastapi import APIRouter

    from module_system.controller.admin.announcement.vo.announcement_save_req_vo import (
        AnnouncementSaveReqVO,
    )

    router = APIRouter()

    @router.put("/update")
    def update(body: AnnouncementSaveReqVO):
        raise AssertionError

    validator = ArgumentUtils(router.routes[0])
    spec = ToolSpec(
        route_key="PUT /admin-api/system/announcement/update",
        definition_hash="b" * 64,
        effect="write",
        summary="修改公告",
        input_schema=validator.schema,
    )
    case.tools.module_counts.return_value = ()
    case.tools.search.return_value = SearchResult(modules=(), specs=(spec,), more=(), total=1)
    case.tools.prepare.side_effect = lambda current, call: validator.normalize(
        current, call.arguments
    )
    body = dict(
        id="7", title="改名", content="private-content", status=2, publisher="渡山助理", category=1
    )
    calls = iter([("search_tools", {"query": "公告"}), ("t1_1", {"body": body})])
    requests = []

    class Provider(BaseProvider):
        async def stream(self, target, request):
            requests.append(request)
            call = next(calls, None)
            if call is not None:
                name, args = call
                yield ToolDeltaChunk(
                    kind="tool_delta",
                    index=0,
                    call_id=name,
                    name=name,
                    arguments_delta=json.dumps(args),
                )
                yield FinishChunk(kind="finish", reason="tool_calls")
            else:
                yield TextChunk(kind="text", text=expected)
                yield FinishChunk(kind="finish", reason="stop")

    models = case.actions.models
    models.open_model = lambda current: nullcontext(
        SimpleNamespace(protocol="test", context_tokens=32768, output_tokens=512)
    )
    handlers = SimpleNamespace(providers={"test": Provider()}, chain=AsyncMock())
    receipts = case.actions.receipts
    engine = ToolCallingEngine(
        handlers, models, case.tools, case.actions, case.usage, receipts.dates, receipts.translator
    )
    turn = await case.chat.begin(question(case, "给公告改名"))
    conn = HTTPConnection({"type": "http", "headers": [(b"accept-language", language.encode())]})
    with RequestContext.bind(conn, uuid4().hex, "127.0.0.1"):
        events = [event async for event in engine.stream(turn)]
    assert events[-1].type == "done" and not any(e.type == "waiting" for e in events)
    assistant, feedback = requests[-1].messages[-2:]
    assert assistant.call.arguments == {}
    reason = json.loads(feedback.content)["reason"]
    assert "body.status" in reason and expected in reason
    if language == "en-US":
        assert reason.startswith("body.status: ")
    assert "private-content" not in requests[-1].model_dump_json()
    assert (await case.actions.turn(key(turn))).action is None


@pytest.mark.parametrize("source", ["absent", "partial", "omitted", "other_resource"])
async def test_reject_unread_clear_before_saving(case, source):
    turn = await case.chat.begin(question(case, "给渡山加备注"))
    call = preview_command(
        command(),
        SimpleNamespace(),
        "PUT /admin-api/member/user/update",
        id="7",
        remark="经常回访",
        mobile=None,
        email="",
        tagIds=[],
    )
    record = read("member/user/get", {"id": "7", "remark": None})
    if source == "omitted":
        record = record.model_copy(
            update={
                "data": {"id": "7", "mobile": None, "email": "", "tagIds": []},
                "omitted": ("mobile", "email", "tagIds"),
            }
        )
    if source == "other_resource":
        record = read(
            "system/user/get",
            {"id": "7", "mobile": "13800138000", "email": "a@example.com", "tagIds": ["9"]},
        )
    member = read("member/user/simple-page", {"items": [{"id": "7", "nickname": "渡山"}]})
    reads = (member,) if source == "absent" else (member, record)
    with pytest.raises(ServiceException) as error:
        await case.actions.save(turn, call, reads)
    assert error.value.error_code.code == 1022017
    assert (
        "手机号" in error.value.format_args[0]
        and "邮箱" in error.value.format_args[0]
        and "标签" in error.value.format_args[0]
    )
    assert (await case.actions.turn(key(turn))).action is None


@pytest.mark.parametrize("current", ["old", None])
async def test_allow_only_read_clear_or_unchanged(case, current):
    turn = await case.chat.begin(question(case, "清空品牌图标"))
    call = preview_command(
        command(), SimpleNamespace(), "PUT /admin-api/product/brand/update", id="7", logoUrl=None
    )
    reads = (read("product/brand/page", {"items": [{"id": "7", "logoUrl": current}]}),)
    if current is None:
        with pytest.raises(ServiceException) as error:
            await case.actions.save(turn, call, reads)
        assert error.value.error_code == AiErrorCodes.NO_CHANGES
    else:
        proposal = await case.actions.save(turn, call, reads)
        assert proposal.preview[-1].value_text == "清空"


async def test_create_is_not_unread_clear(case):
    turn = await case.chat.begin(question(case, "新增品牌"))
    call = preview_command(
        command(),
        SimpleNamespace(),
        "POST /admin-api/product/brand/create",
        name="青山",
        logoUrl=None,
    )
    assert (await case.actions.save(turn, call, ())).id


async def test_turn_and_messages_read_translated_errors_without_placeholders(case):
    for code in (1022014, 1022013, 987654321):
        turn = await case.chat.begin(question(case))
        await case.chat.finish(turn, "failed", None, code)
        for language in ("zh-CN", "en-US"):
            conn = HTTPConnection(
                {"type": "http", "headers": [(b"accept-language", language.encode())]}
            )
            with RequestContext.bind(conn, uuid4().hex, "127.0.0.1"):
                reply = (await case.actions.turn(key(turn))).to_response()
                messages = await case.chat.messages(
                    HistoryQueryReqVO(conversation_id=case.conv, page=1, page_size=2)
                )
                texts = [
                    reply["errorText"],
                    *(m.to_response()["errorText"] for m in messages.items),
                ]
                assert len(texts) == 3 and len(set(texts)) == 1
                if code == 1022014:
                    assert ("密钥" if language == "zh-CN" else "key") in texts[0]
                else:
                    assert texts[0] is None


def test_generated_refund_number_is_only_in_the_sealed_command(preview_case):
    builder, base, row = preview_case
    number = "ABCD" + "4" * 28
    call = preview_command(
        base, row, "POST /admin-api/pay/refund/create", orderId="7", bizRefundNo=number
    )
    del call.spec.input_schema["properties"]["body"]["properties"]["bizRefundNo"]
    saved = builder.with_snapshot(call, ())
    assert not builder.unverified_fields(SimpleNamespace(text="退款", history=()), saved, ())
    proposal = round_trip(builder, row, saved)
    assert builder.decode(row).normalized.body["bizRefundNo"] == number
    assert number not in proposal.model_dump_json()
    assert "bizRefundNo" not in proposal.model_dump_json()
    assert number not in builder.history(row, datetime(2026, 1, 1))


@pytest.mark.parametrize("order", ["segment_first", "member_first", "member_only"])
def test_segment_members_never_supply_a_segment_snapshot(preview_case, order):
    builder, base, row = preview_case
    segment = read("member/segment/get", {"id": "71", "name": "华东客户", "status": 0})
    members = read(
        "member/segment/user-page", {"items": [{"id": 71, "nickname": "渡山四号", "status": 1}]}
    )
    reads = {
        "segment_first": (segment, members),
        "member_first": (members, segment),
        "member_only": (members,),
    }[order]
    call = preview_command(
        base, row, "PUT /admin-api/member/segment/update-status", id="71", status=1
    )
    saved = builder.with_snapshot(call, reads)
    proposal = round_trip(builder, row, saved)
    assert proposal.targets[0].name == (None if order == "member_only" else "华东客户")
    assert not proposal.preview[-1].unchanged
    assert saved.snapshot.current.get("body.status") == (None if order == "member_only" else 0)
    member = preview_command(base, row, "PUT /admin-api/member/user/update", id=71, status=0)
    proposal = round_trip(builder, row, builder.with_snapshot(member, reads))
    assert proposal.targets[0].name == "渡山四号"
    assert proposal.preview[-1].current_text == "开启"


def test_excluded_rows_cannot_supply_names_or_values(preview_case):
    builder, base, row = preview_case
    call = preview_command(base, row, "PUT /admin-api/member/user/update", id="9", status=1)
    for route in ("credentials", "online-devices", "point-adjustment"):
        saved = builder.with_snapshot(
            call, (read(f"member/user/{route}", {"id": "9", "name": "设备", "status": 1}),)
        )
        assert builder.proposal(row, saved).targets[0].name is None
        assert not saved.snapshot.current


@pytest.mark.parametrize(
    "path",
    [
        "conversation/open-direct",
        "message/send",
        "service/claim",
        "service/end",
        "service/transfer",
        "service/message/send",
    ],
)
def test_im_recipient_is_business_content(preview_case, path):
    builder, base, row = preview_case
    direct = path == "conversation/open-direct"
    key = "peerId" if direct else "conversationId"
    call = preview_command(base, row, f"POST /admin-api/im/{path}", **{key: "42"})
    conversation = read(
        "im/conversation/page",
        {
            "items": [
                {"id": 91, "conversationId": "42", "peerNickname": "渡山五号", "title": "错误标题"}
            ]
        },
    )
    employee = read("system/user/get", {"id": 42, "nickname": "渡山运营"})
    field = round_trip(builder, row, builder.with_snapshot(call, (employee, conversation))).preview[
        0
    ]
    assert not field.technical
    assert field.value_text == ("渡山运营" if direct else "渡山五号")
    unknown = builder.proposal(row, builder.with_snapshot(call, ())).preview[0]
    assert "42" in unknown.value_text


@pytest.mark.parametrize("new", [["8", "10"], ["8"], [], ["8", "9"]])
def test_id_list_differences_persist_without_repeating_unchanged(preview_case, new):
    builder, base, row = preview_case
    call = preview_command(base, row, "PUT /admin-api/member/user/update", id="12", tagIds=new)
    saved = builder.with_snapshot(
        call,
        (
            read("member/user/get", {"id": 12, "tagIds": [8, 9]}),
            read(
                "member/tag/list",
                [
                    {"id": 8, "name": "重点"},
                    {"id": "9", "name": "新人"},
                    {"id": 10, "name": "客户"},
                ],
            ),
        ),
    )
    field = round_trip(builder, row, saved).preview[-1]
    assert field.current_text is None
    assert ("新增：客户" in field.value_text) == ("10" in new)
    assert ("去掉：" in field.value_text) == ("9" not in new)
    assert ("新人" in field.value_text) == ("9" not in new)
    assert ("重点" in field.value_text) == ("8" not in new)
    assert field.unchanged == (new == ["8", "9"])
    if new:
        assert f"{len(set(new) & {'8', '9'})} 项没有变化" in field.value_text
    conn = HTTPConnection({"type": "http", "headers": [(b"accept-language", b"en-US")]})
    with RequestContext.bind(conn, uuid4().hex, "127.0.0.1"):
        english = builder.proposal(row, builder.decode(row)).preview[-1].value_text
        assert ("Removed" in english) == ("9" not in new)
        assert ("Added" in english) == ("10" in new)


def test_removed_ids_without_names_and_sensitive_names_in_history(preview_case):
    builder, base, row = preview_case
    call = preview_command(base, row, "PUT /admin-api/system/user/update", id="8", postIds=["7"])
    saved = builder.with_snapshot(
        call,
        (
            read("system/user/get", {"id": 8, "postIds": [7, 8, 9]}),
            read("system/dept/post/page", {"items": [{"id": "8", "username": "敏感岗位"}]}),
        ),
    )
    field = round_trip(builder, row, saved).preview[-1]
    assert (
        "敏感岗位" in field.value_text and "#9" in field.value_text and "#7" not in field.value_text
    )
    assert "敏感岗位" not in builder.history(row, datetime(2026, 1, 1))


@pytest.mark.parametrize(
    ("path", "warning"),
    [
        ("pay/refund/create", "会发起或重试退款，款项可能实际退回付款人。"),
        (
            "system/permission/assign-user-role",
            "会用这里列出的角色替换该员工原来的全部角色，没列出的会被收回。",
        ),
        (
            "system/permission/assign-role-menu",
            "会用这里列出的菜单替换该角色原来的全部菜单权限，没列出的会被收回。",
        ),
        (
            "system/permission/assign-role-data-scope",
            "会整体替换该角色的数据范围，没列出的部门将看不到。",
        ),
        ("product/brand/create", None),
    ],
)
def test_caution_uses_request_language_in_proposal_and_receipt(preview_case, path, warning):
    builder, base, row = preview_case
    call = preview_command(base, row, f"POST /admin-api/{path}")
    proposal = round_trip(builder, row, call)
    assert proposal.caution == warning
    assert builder.receipt(row, builder.decode(row), datetime(2026, 1, 1)).caution == warning
    connection = HTTPConnection({"type": "http", "headers": [(b"accept-language", b"en-US")]})
    with RequestContext.bind(connection, uuid4().hex, "127.0.0.1"):
        receipt = builder.receipt(row, builder.decode(row), datetime(2026, 1, 1))
        assert ActionRespVO.model_validate(receipt).to_response()["caution"] == receipt.caution
        if warning is None:
            assert receipt.caution is None
        else:
            assert ("refund" if path.startswith("pay/") else "replace") in receipt.caution.lower()


@pytest.mark.parametrize("testcase", ["unread", "missing", "partial", "limit", "empty"])
async def test_unread_list_cannot_be_submitted(case, testcase):
    turn = await case.chat.begin(question(case, "调整规格"))
    values = [{"id": str(n), "name": f"款式{n}"} for n in range(1, 21)]
    call = preview_command(
        command(),
        SimpleNamespace(),
        "PUT /admin-api/product/property/update",
        id="8",
        name="款式",
        values=[] if testcase == "empty" else values,
    )
    data = {"id": 8, "name": "款式"}
    if testcase == "limit":
        data["values"] = values
    if testcase == "partial":
        data["values"] = [{"id": "1"}]
    result = read("product/property/page", {"items": [data]})
    if testcase == "limit":
        result = result.model_copy(update={"omitted": ("items[].values",)})
    if testcase == "unread":
        result = read("product/property/page", {"items": [{"id": "8"}]})
    with pytest.raises(ServiceException) as error:
        await case.actions.save(turn, call, (result,))
    assert error.value.error_code.code == 1022018
    assert (await case.actions.turn(key(turn))).action is None


async def test_unread_id_list_refused_but_complete_lists_and_text_allowed(case):
    turn = await case.chat.begin(question(case, "改标签和备注"))
    call = preview_command(
        command(),
        SimpleNamespace(),
        "PUT /admin-api/member/user/update",
        id="8",
        tagIds=["4"],
        mark="已联系",
    )
    result = read("member/user/get", {"id": 8, "tagIds": [4, 5]})
    with pytest.raises(ServiceException) as error:
        await case.actions.save(turn, call, (result.model_copy(update={"omitted": ("tagIds",)}),))
    assert error.value.error_code.code == 1022018
    proposal = await case.actions.save(turn, call, (result,))
    assert "去掉：" in proposal.preview[1].value_text and "#5" in proposal.preview[1].value_text
    assert proposal.preview[-1].current_text == "AI 没有读到原来的内容"


@pytest.mark.parametrize(
    ("path", "field"), [("system/user/profile", "bio"), ("system/oauth2/user", "nickname")]
)
async def test_self_update_uses_last_single_read(case, path, field):
    turn = await case.chat.begin(question(case, "清空个人资料"))
    call = preview_command(
        command(), SimpleNamespace(), f"PUT /admin-api/{path}/update", **{field: None}
    )
    with pytest.raises(ServiceException) as error:
        await case.actions.save(turn, call, ())
    assert error.value.error_code == AiErrorCodes.UNREAD_CLEAR
    reads = (
        read(path + "/get", {field: "旧"}),
        read(path + "/get", {field: "本人简介"}),
        read("system/user/profile/online-devices", [{field: "其他设备"}]),
    )
    proposal = await case.actions.save(turn, call, reads)
    assert proposal.preview[0].current_text == "本人简介"
    assert proposal.preview[0].value_text == "清空"


def test_parameterized_single_read_must_match_latest_record(preview_case):
    builder, base, row = preview_case
    call = preview_command(
        base, row, "PUT /admin-api/bpm/rule/update", bizType="A", firstUserIds=["3"], enabled=True
    )
    rule = read("bpm/rule/get", {"bizType": "A", "firstUserIds": ["3"], "enabled": True}, "bizType")
    saved = builder.with_snapshot(call, (rule,))
    assert builder.unchanged_update(saved)
    different = read(
        "bpm/rule/get", {"bizType": "B", "firstUserIds": ["3"], "enabled": True}, "bizType"
    )
    assert not builder.with_snapshot(call, (rule, different)).snapshot.current
    codegen = preview_command(
        base, row, "PUT /admin-api/infra/codegen/update", table={"id": "2"}, columns=[]
    )
    detail = read("infra/codegen/detail", {"table": {"id": "2"}, "columns": []}, "tableId")
    assert not builder.with_snapshot(codegen, (detail,)).snapshot.current


@pytest.mark.parametrize("nested", [False, True])
async def test_rename_segment_requires_complete_rule(case, nested):
    turn = await case.chat.begin(question(case, "只改分群名称"))
    rule = {
        "logicalOperator": "and",
        "conditions": [{"field": "nickname", "operator": "is_not_null"}],
    }
    record = read("member/segment/get", {"id": "7", "name": "原名称", "ruleExpression": rule}, "id")
    call = preview_command(
        command(),
        SimpleNamespace(),
        "PUT /admin-api/member/segment/update",
        id="7",
        name="活跃会员",
        ruleExpression=rule,
    )
    if nested:
        record = record.model_copy(update={"omitted": ("ruleExpression.groups",)})
        with pytest.raises(ServiceException) as exc:
            await case.actions.save(turn, call, (record,))
        assert exc.value.error_code == AiErrorCodes.UNREAD_LIST
        assert (await case.actions.turn(key(turn))).action is None
    else:
        proposal = await case.actions.save(turn, call, (record,))
        assert proposal.preview[-1].unchanged and not proposal.preview[-2].unchanged


@pytest.mark.parametrize(
    ("write", "query", "owner", "field"),
    [
        ("assign-role-menu", "list-role-menus", "roleId", "menuIds"),
        ("assign-user-role", "list-user-roles", "userId", "roleIds"),
    ],
)
@pytest.mark.parametrize("count", [None, 21, 3])
async def test_replace_permissions_needs_complete_read(case, write, query, owner, field, count):
    turn = await case.chat.begin(question(case, "保留已有权限并新增一项"))
    ids = [str(i) for i in range(1, 21 if count != 3 else 4)]
    call = preview_command(
        command(),
        SimpleNamespace(),
        "POST /admin-api/system/permission/" + write,
        **{owner: "7", field: [*ids, "22"], "authorizationRevision": 1},
    )
    record = read(
        "system/permission/" + query, {owner: "7", field: ids, "authorizationRevision": 1}, owner
    )
    if count == 21:
        record = record.model_copy(update={"omitted": (field,)})
    if count != 3:
        with pytest.raises(ServiceException) as exc:
            await case.actions.save(turn, call, () if count is None else (record,))
        assert exc.value.error_code == AiErrorCodes.UNREAD_LIST
        assert (await case.actions.turn(key(turn))).action is None
    else:
        proposal = await case.actions.save(turn, call, (record,))
        changed = next(p for p in proposal.preview if p.field == "body." + field)
        assert changed.value_text == "新增：#22（未查到名称）\n其余 3 项没有变化"


@pytest.mark.parametrize("scope", [{"dataScope": 1}, {"dataScope": 2, "dataScopeDeptIds": ["8"]}])
async def test_role_data_scope_requires_read_only_for_department_list(case, scope):
    turn = await case.chat.begin(question(case, "修改角色数据范围"))
    call = preview_command(
        command(),
        SimpleNamespace(),
        "POST /admin-api/system/permission/assign-role-data-scope",
        roleId="7",
        authorizationRevision=1,
        **scope,
    )
    if "dataScopeDeptIds" in scope:
        with pytest.raises(ServiceException) as exc:
            await case.actions.save(turn, call, ())
        assert exc.value.error_code == AiErrorCodes.UNREAD_LIST
    else:
        proposal = await case.actions.save(turn, call, ())
        pending = (await case.actions.turn(key(turn))).action
        assert (
            pending.state == "pending"
            and proposal.caution == "会整体替换该角色的数据范围，没列出的部门将看不到。"
        )


@pytest.mark.parametrize(
    ("locale", "top"), [("zh-CN", "无（顶级）"), ("en-US", "None (top level)")]
)
def test_create_preview_omits_null_and_names_top_level(preview_case, locale, top):
    builder, base, row = preview_case
    create = preview_command(
        base,
        row,
        "POST /admin-api/product/category/create",
        name="课程",
        parentId="0",
        imageUrl=None,
    )
    connection = HTTPConnection(
        {"type": "http", "headers": [(b"accept-language", locale.encode())]}
    )
    with RequestContext.bind(connection, uuid4().hex, "127.0.0.1"):
        proposal = round_trip(builder, row, builder.with_snapshot(create, ()))
        assert [p.field for p in proposal.preview] == ["body.name", "body.parentId"]
        assert proposal.preview[-1].value_text == top
        assert builder.decode(row).normalized.body["imageUrl"] is None


def test_update_preview_keeps_clear_and_top_level_original(preview_case):
    builder, base, row = preview_case
    call = preview_command(
        base, row, "PUT /admin-api/system/dept/update", id="6", parentId="5", phone=None
    )
    source = read(
        "system/dept/list",
        [{"id": 6, "parentId": 0, "phone": "12345"}, {"id": 5, "name": "市场部"}],
    )
    _, parent, phone = round_trip(builder, row, builder.with_snapshot(call, (source,))).preview
    assert (phone.current_text, phone.value_text) == ("12345", "清空")
    assert (parent.current_text, parent.value_text) == ("无（顶级）", "市场部")


@pytest.mark.parametrize(
    ("route", "field", "new", "description", "source", "expected"),
    [
        (
            "PUT /admin-api/system/user/update",
            "deptId",
            "5",
            "部门编号",
            "system/dept/list",
            "部门",
        ),
        (
            "PUT /admin-api/system/dept/update",
            "parentId",
            "5",
            "父部门 ID",
            "system/dept/list",
            "父部门",
        ),
        (
            "POST /admin-api/member/tag/update-user-tag",
            "userIds",
            ["5"],
            "会员用户编号列表",
            "member/user/page",
            "会员用户",
        ),
        (
            "POST /admin-api/member/tag/update-user-tag",
            "userIds",
            ["5", "6"],
            "会员用户 ID 列表",
            "member/user/page",
            "会员用户 ID 列表",
        ),
        (
            "PUT /admin-api/system/user/update",
            "deptId",
            "6",
            "部门编号",
            "system/dept/list",
            "部门编号",
        ),
    ],
)
def test_named_reference_label(preview_case, route, field, new, description, source, expected):
    builder, base, row = preview_case
    call = preview_command(base, row, route, **{field: new})
    call.spec.input_schema["properties"]["body"]["properties"][field]["description"] = description
    saved = builder.with_snapshot(call, (read(source, {"items": [{"id": "5", "name": "渡山"}]}),))
    assert builder.proposal(row, saved).preview[0].label == expected


def test_named_reference_english_label(preview_case):
    builder, base, row = preview_case
    call = preview_command(base, row, "POST /admin-api/im/conversation/open-direct", peerId="5")
    saved = builder.with_snapshot(
        call, (read("system/user/get", {"id": 5, "nickname": "渡山助理一号"}),)
    )
    conn = HTTPConnection({"type": "http", "headers": [(b"accept-language", b"en-US")]})
    with RequestContext.bind(conn, uuid4().hex, "127.0.0.1"):
        assert builder.proposal(row, saved).preview[0].label == "Other participant"
