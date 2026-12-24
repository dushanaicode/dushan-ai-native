import asyncio
from contextlib import nullcontext
from types import SimpleNamespace
from unittest.mock import AsyncMock, Mock
from uuid import uuid4

import pytest
from fastapi import FastAPI
from httpx import ASGITransport, AsyncClient
from pydantic import ValidationError

from fixtures.config_factory import ConfigFactory
from framework.common.exception import ConfigurationException
from framework.common.exception.exceptions.rate_limit_exception import RateLimitException
from framework.common.page import DataPaginator, PageQuery, PageResult, PageSettings
from framework.starter_data_permission.public import (
    DataPermissionErrorCodes,
    DataPermissionException,
    DataScope,
    DataScopeRule,
)
from framework.starter_security.public import SecurityErrorCodes, SecurityException, SecurityRealm
from framework.starter_web.public import RoutePolicy
from framework.starter_websocket.public import WebSocketErrorCodes, WebSocketException
from module_im.controller.admin.config_controller import config_router
from module_im.controller.admin.conversation_controller import conversation_router
from module_im.controller.admin.message_controller import message_router
from module_im.controller.admin.service_controller import service_router as desk_router
from module_im.controller.admin.vo import (
    ImConfigSaveReqVO,
    MessageListReqVO,
    OpenDirectReqVO,
    SendMessageReqVO,
)
from module_im.controller.app.service_controller import service_router as member_router
from module_im.controller.service_vo import ActionReqVO, TransferReqVO
from module_im.dal.dataobject.im_config_do import ImConfigDO
from module_im.framework.websocket.im_realtime_payload import ImRealtimePayload
from module_im.framework.websocket.im_realtime_projection import ImRealtimeProjection
from module_im.framework.websocket.im_socket_audience import IM_POLICY
from module_im.router import routers
from module_im.service.config.im_config_service_impl import ImConfigServiceImpl
from module_im.service.conversation.im_conversation_access_service_impl import (
    ImConversationAccessServiceImpl,
)
from module_im.service.desk.access import now
from module_im.service.desk.dispatch import ServiceDispatch
from module_im.service.desk.workbench import ServiceWorkbench
from module_im.service.message.im_message_service_impl import ImMessageServiceImpl
from module_im.service.realtime.im_realtime_service_impl import ImRealtimeServiceImpl
from module_system.service.permission.permission_service_impl import PermissionServiceImpl


@pytest.fixture
def single_slot_service():
    service = ImMessageServiceImpl()
    service.security = Mock()
    service.database = SimpleNamespace(
        settings=SimpleNamespace(
            sources=[SimpleNamespace(role="primary", pool=SimpleNamespace(size=4))]
        )
    )
    return service


async def test_three_sends_share_one_slot_in_arrival_order(single_slot_service):
    service = single_slot_service
    order = []

    async def send(req, sender):
        order.append(("start", req.text))
        await asyncio.sleep(0)
        order.append(("end", req.text))
        return req.text

    service._send = send
    requests = [
        SendMessageReqVO(conversationId="1", requestId=str(uuid4()), text=text)
        for text in ("a", "b", "c")
    ]
    assert await asyncio.gather(*(service.send(req) for req in requests)) == ["a", "b", "c"]
    assert order == [(phase, text) for text in "abc" for phase in ("start", "end")]


@pytest.mark.parametrize("cancel", [False, True], ids=["timeout", "cancel"])
async def test_send_wait_ends_before_write_and_active_cancellation_releases_slot(
    single_slot_service, cancel
):
    service = single_slot_service
    entered = asyncio.Event()

    async def in_flight(req, sender):
        entered.set()
        await asyncio.Future()

    service._send = AsyncMock(side_effect=in_flight)
    request = SendMessageReqVO(conversationId="1", requestId=str(uuid4()), text="x")
    active = asyncio.create_task(service.send(request))
    try:
        await asyncio.wait_for(entered.wait(), 1)
        waiting = asyncio.create_task(service.send(request))
        if cancel:
            await asyncio.sleep(0)
            waiting.cancel()
            with pytest.raises(asyncio.CancelledError):
                await waiting
        else:
            loop = asyncio.get_running_loop()
            start = loop.time()
            async with asyncio.timeout(5):
                with pytest.raises(RateLimitException):
                    await waiting
            assert loop.time() - start >= 2.9
        assert service._send.await_count == 1
    finally:
        active.cancel()
        with pytest.raises(asyncio.CancelledError):
            await active
    service._send = AsyncMock(return_value="receipt")
    assert await asyncio.wait_for(service.send(request), 1) == "receipt"


async def test_send_write_timeout_is_not_a_queue_rejection(single_slot_service):
    service = single_slot_service
    service._send = AsyncMock(side_effect=[TimeoutError(), "receipt"])
    request = SendMessageReqVO(conversationId="1", requestId=str(uuid4()), text="x")
    with pytest.raises(TimeoutError):
        await service.send(request)
    assert await asyncio.wait_for(service.send(request), 1) == "receipt"


def test_service_routes_require_the_correct_account_domain_and_permission():
    app = FastAPI()
    for router in routers:
        app.include_router(router)
    paths = app.openapi()["paths"]
    shared = {
        "message/list": "get",
        "message/send-result": "get",
        "action-result": "get",
        "message/send": "post",
    }
    for prefix, endpoints, router, policy in (
        (
            "/app-api/im/service/",
            {**shared, "current": "get", "enter": "post"},
            member_router,
            RoutePolicy(domain="member", realm=SecurityRealm.ACCOUNT),
        ),
        (
            "/admin-api/im/service/",
            {
                **shared,
                "workbench": "get",
                "claim": "post",
                "agents": "get",
                "transfer": "post",
                "end": "post",
                "online": "post",
                "heartbeat": "post",
                "offline": "post",
            },
            desk_router,
            RoutePolicy(
                domain="admin", realm=SecurityRealm.ACCOUNT, permissions=("im:service:serve",)
            ),
        ),
    ):
        assert {
            path.removeprefix(prefix): list(methods)
            for path, methods in paths.items()
            if path.startswith(prefix)
        } == {path: [method] for path, method in endpoints.items()}
        for route in router.routes:
            assert getattr(route.endpoint, RoutePolicy.ATTRIBUTE) == policy
    assert list(paths["/app-api/im/websocket-ticket"]) == ["post"]


async def test_workbench_batches_nicknames_for_serving_and_waiting_members():
    desk = ServiceWorkbench()
    desk.database = SimpleNamespace(transaction=nullcontext)
    desk.paginator = DataPaginator(ConfigFactory.build(PageSettings, "page"))
    agent = SimpleNamespace(lease_version=1, lease_until=now())
    config = ImConfigDO(assignment_mode="claim", max_concurrent_per_agent=5)
    active = [
        SimpleNamespace(
            conversation_id=100 + n,
            member_id=n,
            current_reception_id=10 + n,
            queue_no=20 + n,
            round_no=2,
            version=3,
            state="serving",
        )
        for n in (1, 2)
    ]
    waiting = [
        SimpleNamespace(
            conversation_id=100 + n,
            member_id=n,
            queue_no=n,
            queued_at=now(),
            round_no=1,
            version=1,
            state="waiting",
        )
        for n in (3, 4)
    ]
    names = {1: "渡山", 2: None, 3: None, 4: "渡山一号"}
    members = AsyncMock(return_value={n: SimpleNamespace(nickname=v) for n, v in names.items()})
    desk.access = SimpleNamespace(
        account=Mock(return_value=10),
        require_agent=AsyncMock(return_value=(1, "客服")),
        verify_revision=AsyncMock(),
        agents=SimpleNamespace(find=AsyncMock(return_value=agent)),
        on_shift=Mock(return_value=True),
        sessions=SimpleNamespace(
            active=AsyncMock(return_value=active),
            reception_marks=AsyncMock(return_value={11: (2, "claim"), 12: (3, "auto")}),
            waiting_page=AsyncMock(return_value=PageResult(items=waiting, total=2)),
        ),
        members=SimpleNamespace(get_user_map=members),
    )
    desk.dispatch = ServiceDispatch()
    desk.dispatch.access = desk.access
    desk.dispatch.recover = AsyncMock()
    desk.dispatch.configs = SimpleNamespace(get_config=AsyncMock(return_value=config))

    result = await desk.workbench(PageQuery(page=1, pageSize=2))
    data = result.model_dump(mode="json", by_alias=True)
    members.assert_awaited_once_with({1, 2, 3, 4})
    assert [row["queueNo"] for row in data["serving"]["items"]] == ["21", "22"]
    assert [row["memberNickname"] for row in data["serving"]["items"]] == ["渡山", None]
    assert [row["memberNickname"] for row in data["waiting"]["items"]] == [None, "渡山一号"]


def test_member_service_responses_do_not_include_member_nickname():
    app = FastAPI()
    app.include_router(member_router)
    schemas = app.openapi()["components"]["schemas"]
    for model in ("CurrentWaitingRespVO", "CurrentServingRespVO", "EndedRespVO"):
        assert "memberNickname" not in schemas[model]["properties"]


def test_transfer_requires_explicit_target_and_cannot_supply_the_source():
    action = dict(requestId=str(uuid4()), conversationId="42", expectedVersion=1, leaseVersion=1)
    with pytest.raises(ValidationError):
        TransferReqVO(**action)
    for invalid in (None, 0, "0", "-1", "9223372036854775808"):
        with pytest.raises(ValidationError):
            TransferReqVO(**action, targetAgentId=invalid)
    with pytest.raises(ValidationError):
        TransferReqVO(**action, targetAgentId="2", agentId="1")
    with pytest.raises(ValidationError):
        ActionReqVO(**action, targetAgentId="2")
    assert (
        TransferReqVO(**action, targetAgentId="9007199254740993").target_agent_id
        == 9007199254740993
    )


def test_chat_and_configuration_routes_have_separate_permissions():
    app = FastAPI()
    for router in routers:
        app.include_router(router)
    paths = app.openapi()["paths"]
    assert {
        path.removeprefix("/admin-api/im/"): list(methods)
        for path, methods in paths.items()
        if not path.startswith(("/app-api/", "/admin-api/im/service/"))
    } == {
        "conversation/open-direct": ["post"],
        "conversation/page": ["get"],
        "message/send": ["post"],
        "message/list": ["get"],
        "message/send-result": ["get"],
        "config/get": ["get"],
        "config/save": ["put"],
    }
    assert IM_POLICY == RoutePolicy(
        domain="admin", realm=SecurityRealm.ACCOUNT, permissions=("im:chat:use",)
    )

    for router in (conversation_router, message_router):
        for route in router.routes:
            assert getattr(route.endpoint, RoutePolicy.ATTRIBUTE) == IM_POLICY

    policies = {
        route.path: getattr(route.endpoint, RoutePolicy.ATTRIBUTE) for route in config_router.routes
    }
    assert policies == {
        "/config/get": RoutePolicy(
            domain="admin", realm=SecurityRealm.ACCOUNT, permissions=("im:config:query",)
        ),
        "/config/save": RoutePolicy(
            domain="admin",
            realm=SecurityRealm.ACCOUNT,
            permissions=("im:config:query", "im:config:save"),
        ),
    }


@pytest.mark.parametrize(
    "field,value",
    [
        ("text", ""),
        ("text", " \t\n"),
        ("text", "a\x00b"),
        ("text", "\ud800"),
        ("text", "😊" * 2001),
        ("requestId", "5A31B1D9-2716-462D-95EC-EE2DDE10261D"),
        ("requestId", "a" * 36),
        ("conversationId", 123),
        ("conversationId", "01"),
        ("conversationId", "0"),
        ("conversationId", str(2**63)),
        ("senderId", "1"),
    ],
)
def test_reject_invalid_inputs(field, value):
    data = {"conversationId": "1", "requestId": str(uuid4()), "text": "ok"}
    data[field] = value
    with pytest.raises(ValidationError):
        SendMessageReqVO.model_validate(data)


def test_preserve_large_ids_and_text_and_cursor_zero():
    largest = str(2**63 - 1)
    assert OpenDirectReqVO(peerId=largest).peer_id == int(largest)
    text = "  <p>\n" + "😊" * 1994
    assert SendMessageReqVO(conversationId=largest, requestId=str(uuid4()), text=text).text == text
    assert MessageListReqVO(conversationId=largest, afterSeq="0").after_seq == 0
    for extra in (
        {"afterSeq": "0", "beforeSeq": "2"},
        {"beforeSeq": "0"},
        {"limit": 0},
        {"limit": 101},
        {"senderId": "3"},
    ):
        with pytest.raises(ValidationError):
            MessageListReqVO(conversationId=largest, **extra)
    with pytest.raises(ValidationError):
        ImRealtimePayload(conversationId=largest, seq="2", text="forbidden")


async def test_only_two_targets_and_project_again_after_revocation():
    service = ImRealtimeServiceImpl()
    identity = SimpleNamespace(account_id="11")

    async def recheck(sender, policy, deliver):
        assert sender is identity and policy == IM_POLICY
        await deliver(identity)

    service.settings = SimpleNamespace(ws_mode="direct")
    service.gateway = SimpleNamespace(publish=AsyncMock(side_effect=[TimeoutError(), 1]))
    service.security = SimpleNamespace(run_session_reference=AsyncMock(side_effect=recheck))
    service.access = SimpleNamespace(delivery_targets=AsyncMock(return_value=(11, 22)))
    send = AsyncMock(
        side_effect=[WebSocketException(WebSocketErrorCodes.CLOSED), SimpleNamespace(accepted=1)]
    )
    service.websocket = SimpleNamespace(send=send)
    await service.notify_committed(sender=identity, conversation_id=3, seq=1)
    assert [call.args[0].member_id for call in send.await_args_list] == ["11", "22"]
    assert all(call.args[0].audience == "im" for call in send.await_args_list)
    msg = send.await_args_list[-1].args[1]
    assert msg.type == "im-message" and msg.payload == {"conversationId": "3", "seq": "1"}
    projector = ImRealtimeProjection()
    projector.access = service.access
    receiver = SimpleNamespace(account_id="22")
    projector.security = SimpleNamespace(require=lambda: receiver)
    payload = ImRealtimePayload.model_validate(msg.payload)
    assert await projector.project(payload, None) is payload
    receiver.account_id = "33"
    assert await projector.project(payload, None) is None
    receiver.account_id = "22"
    projector.access.delivery_targets.return_value = None
    assert await projector.project(payload, None) is None
    service.security.run_session_reference.side_effect = SecurityException(
        SecurityErrorCodes.DENIED
    )
    await service.notify_committed(sender=identity, conversation_id=3, seq=1)
    assert send.await_count == 2 and service.security.run_session_reference.await_count == 2
    service.gateway.publish.assert_not_awaited()
    service.settings = SimpleNamespace(ws_mode="gateway")
    service.security.run_session_reference.side_effect = recheck
    service.access.delivery_targets.return_value = (11, 22)
    await service.notify_committed(sender=identity, conversation_id=3, seq=1)
    assert send.await_count == 2
    assert [call.kwargs for call in service.gateway.publish.await_args_list] == [
        {
            "target": {"domain": "admin", "accountId": uid, "audience": "im"},
            "conversationId": "3",
            "seq": "1",
        }
        for uid in ("11", "22")
    ]


@pytest.mark.parametrize(
    ("path", "params"),
    [
        ("conversation/open-direct", {"senderId": "3"}),
        ("message/send", {"audience": "im"}),
        ("conversation/page", {"page_size": "1"}),
        ("message/list", {"conversation_id": "1"}),
        ("message/list", {"conversationId": "1", "after_seq": "0"}),
        ("message/send-result", {"request_id": str(uuid4())}),
    ],
)
async def test_reject_undeclared_query_names(path, params):
    app = FastAPI()
    app.include_router(routers[0])
    for router in (conversation_router, message_router):
        for route in router.routes:
            for dependency in route.dependant.dependencies:
                app.dependency_overrides[dependency.call] = object
    async with AsyncClient(
        transport=ASGITransport(app=app), base_url="http://testserver"
    ) as client:
        url = "/admin-api/im/" + path
        if path == "conversation/open-direct":
            response = await client.post(url, params=params, json={"peerId": "2"})
        elif path == "message/send":
            response = await client.post(
                url,
                params=params,
                json={"conversationId": "1", "requestId": str(uuid4()), "text": "ok"},
            )
        else:
            response = await client.get(url, params=params)
        assert response.status_code == 422
        assert any(item["loc"][0] == "query" for item in response.json()["detail"])


async def test_page_only_excludes_peer_missing_required_department(monkeypatch):
    session = SimpleNamespace(account_id="1", domain="admin", realm=SecurityRealm.ACCOUNT)
    permissions = PermissionServiceImpl()
    permissions.security = SimpleNamespace(require=lambda: session)
    permissions._check_revision = AsyncMock()
    permissions._account_rules = AsyncMock(return_value=(DataScopeRule(scope=DataScope.DEPT_ONLY),))
    permissions.department_memberships = AsyncMock(return_value=frozenset({"1"}))
    missing = SimpleNamespace(all=lambda: [(1, 10), (2, None)])
    valid = SimpleNamespace(all=lambda: [(1, 10), (3, 10)])
    permissions.users = SimpleNamespace(
        read_from_primary=AsyncMock(side_effect=[missing, valid, missing])
    )
    permissions.has_any_permissions = AsyncMock(return_value=True)
    access = ImConversationAccessServiceImpl()
    access.database = SimpleNamespace(transaction=nullcontext)
    access.security = permissions.security
    access.permissions = permissions
    access.paginator = DataPaginator(ConfigFactory.build(PageSettings, "page"))
    access.users = SimpleNamespace(
        get_user_map=AsyncMock(
            return_value={n: SimpleNamespace(id=n, nickname=str(n), status=1) for n in (1, 2, 3)}
        )
    )
    access.participants = SimpleNamespace(mine=AsyncMock(return_value=[12, 13]))
    access.conversations = SimpleNamespace(
        active=AsyncMock(return_value=[SimpleNamespace(id=n, last_seq=1) for n in (12, 13)])
    )
    access._other = AsyncMock(side_effect=lambda cid, current: cid - 10)
    warning = Mock()
    monkeypatch.setattr("loguru.logger.warning", warning)

    page = await access.page(PageQuery(page=1, pageSize=1))
    assert page.total == 1
    assert [item.peer_id for item in page.items] == ["3"]
    warning.assert_called_once()
    assert warning.call_args.args[1:] == (DataPermissionErrorCodes.CONFIGURATION.code,)

    with pytest.raises(DataPermissionException) as denied:
        await access.require_conversation(12)
    assert denied.value.error_code is DataPermissionErrorCodes.CONFIGURATION

    # 相同错误码来自本人查询或权限依赖时，整页仍需失败。
    permissions.users.read_from_primary.side_effect = DataPermissionException(
        DataPermissionErrorCodes.CONFIGURATION
    )
    with pytest.raises(DataPermissionException):
        await access.page(PageQuery())
    access.users.get_user_map.side_effect = DataPermissionException(
        DataPermissionErrorCodes.PROVIDER
    )
    with pytest.raises(DataPermissionException) as failure:
        await access.page(PageQuery())
    assert failure.value.error_code is DataPermissionErrorCodes.PROVIDER
    warning.assert_called_once()


@pytest.mark.parametrize("missing", ["assignmentMode", "maxConcurrentPerAgent", "version"])
def test_config_requires_full_snapshot(missing):
    data = {"assignmentMode": "claim", "maxConcurrentPerAgent": 3, "version": 1}
    del data[missing]
    with pytest.raises(ValidationError):
        ImConfigSaveReqVO.model_validate(data)


@pytest.mark.parametrize(
    "change",
    [
        {"assignmentMode": "direct"},
        {"assignmentMode": "AUTO"},
        {"maxConcurrentPerAgent": 0},
        {"maxConcurrentPerAgent": 101},
        {"maxConcurrentPerAgent": True},
        {"maxConcurrentPerAgent": 1.0},
        {"maxConcurrentPerAgent": "2"},
        {"version": 0},
        {"version": True},
        {"version": "1"},
        {"version": 2**31},
        {"transportMode": "gateway"},
        {"mode": "direct"},
        {"dispatchNo": 0},
        {"assignment_mode": "auto"},
    ],
)
def test_config_rejects_invalid_values_and_non_operational_fields(change):
    data = {"assignmentMode": "claim", "maxConcurrentPerAgent": 3, "version": 1}
    with pytest.raises(ValidationError):
        ImConfigSaveReqVO.model_validate(data | change)


@pytest.mark.parametrize(
    "change",
    [
        {"assignment_mode": "gateway"},
        {"max_concurrent_per_agent": 0},
        {"max_concurrent_per_agent": 101},
        {"version": None},
        {"version": 0},
        {"dispatch_no": -1},
    ],
)
async def test_config_does_not_supply_missing_or_invalid_settings(change):
    data = {
        "assignment_mode": "auto",
        "max_concurrent_per_agent": 100,
        "version": 2,
        "dispatch_no": 3,
    }
    service = ImConfigServiceImpl()
    service.configs = SimpleNamespace(
        get_config=AsyncMock(side_effect=[None, ImConfigDO(**(data | change))])
    )
    for _ in range(2):
        with pytest.raises(ConfigurationException, match="IM 接待配置"):
            await service.get_config()
