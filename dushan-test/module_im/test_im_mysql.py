import asyncio
import os
from contextlib import AsyncExitStack
from contextvars import Context
from datetime import timedelta
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import AsyncMock, Mock
from uuid import uuid4

import pytest
from sqlalchemy import func, select, update

from fixtures.config_factory import ConfigFactory
from fixtures.database_fixtures import owned_mysql_checkout, verified_lifespan
from fixtures.resource_ownership import owned_mysql_database
from framework.common.exception import ServiceException
from framework.common.page import DataPaginator, PageQuery, PageSettings
from framework.starter_database.public import DatabaseException, DatabaseSettings, SessionProvider
from framework.starter_di.public import ApplicationContext
from framework.starter_security.public import SecurityRealm
from module_im.controller.admin.vo import ImConfigSaveReqVO, MessageListReqVO, SendMessageReqVO
from module_im.controller.service_vo import (
    ActionReqVO,
    EnterReqVO,
    ReplyReqVO,
    ServiceSendReqVO,
    TransferReqVO,
)
from module_im.dal.dataobject.im_agent_state_do import ImAgentStateDO
from module_im.dal.dataobject.im_config_do import ImConfigDO
from module_im.dal.mapper.im_agent_state_mapper import ImAgentStateMapper
from module_im.dal.mapper.im_config_mapper import ImConfigMapper
from module_im.dal.mapper.im_conversation_mapper import ImConversationMapper
from module_im.dal.mapper.im_message_mapper import ImMessageMapper
from module_im.dal.mapper.im_participant_mapper import ImParticipantMapper
from module_im.dal.mapper.im_reception_mapper import ImReceptionMapper
from module_im.dal.mapper.im_service_event_mapper import ImServiceEventMapper
from module_im.dal.mapper.im_service_session_mapper import ImServiceSessionMapper
from module_im.definitions.constants.error_code_constants import ErrorCodeConstants
from module_im.service.config.im_config_service_impl import ImConfigServiceImpl
from module_im.service.conversation.im_conversation_access_service_impl import (
    ImConversationAccessServiceImpl,
)
from module_im.service.desk.access import ServiceAccess
from module_im.service.desk.dispatch import ServiceDispatch
from module_im.service.desk.notify import ServiceNotifier
from module_im.service.desk.timeline import ServiceTimeline
from module_im.service.desk.workbench import ServiceWorkbench
from module_im.service.message.im_message_service_impl import ImMessageServiceImpl
from module_im.spi.im_member_retention import ImMemberRetention
from module_system.api.permission.permission_api_impl import PermissionApiImpl
from module_system.api.user.admin_user_api_impl import AdminUserApiImpl
from module_system.dal.dataobject.permission.authorization_revision_do import (
    AuthorizationRevisionDO,
)
from module_system.dal.dataobject.user.admin_user_do import AdminUserDO
from module_system.dal.mapper.user.admin_user_mapper import AdminUserMapper
from module_system.service.permission.authorization_revision_service_impl import (
    AuthorizationRevisionServiceImpl,
)
from module_system.service.permission.permission_service_impl import PermissionServiceImpl
from module_system.service.permission.system_access_policy_service_impl import (
    SystemAccessPolicyServiceImpl,
)


@pytest.fixture
def mysql_source():
    if "DUSHAN_SYSTEM_RESOURCES" not in os.environ:
        pytest.skip("需要本轮独立 MySQL 资源清单 DUSHAN_SYSTEM_RESOURCES")
    root = Path(__file__).resolve().parents[2]
    with owned_mysql_database(
        resource_value=os.environ["DUSHAN_SYSTEM_RESOURCES"],
        default_prefix="im_test_",
        purpose="module_im",
        repo_root=root,
        sql_files=[
            root / "dushan-backend/sql/mysql/system/00_module_system.sql",
            root / "dushan-backend/sql/mysql/system/01_system_data.sql",
            root / "dushan-backend/sql/mysql/infra/00_module_infra.sql",
            root / "dushan-backend/sql/mysql/im/00_module_im.sql",
            root / "dushan-backend/sql/mysql/im/01_im_data.sql",
        ],
    ) as (resources, name, _):
        values = ConfigFactory.values()["config"]["models"]["database"]
        values.update(
            enabled=True,
            health_check_enabled=False,
            id_strategy="snowflake",
            snowflake_machine_id=817,
            sources=[
                dict(
                    name="primary",
                    role="primary",
                    weight=1,
                    tls=None,
                    pool=None,
                    url=f"mysql+aiomysql://root@127.0.0.1:{resources['mysql_port']}/{name}?charset=utf8mb4",
                )
            ],
        )
        yield values, owned_mysql_checkout(resources, name)


@pytest.fixture
async def database(mysql_source):
    values, checkout = mysql_source
    db = SessionProvider(DatabaseSettings.model_validate(values))
    async with verified_lifespan(db.lifespan(), checkout):
        yield db


@pytest.fixture
def isolation_level():
    return "REPEATABLE READ"


@pytest.fixture
async def pair(mysql_source, isolation_level):
    values, verify = mysql_source

    def checkout(connection):
        verify(connection)
        connection.execution_options(isolation_level=isolation_level)
        assert connection.get_isolation_level() == isolation_level

    values["pool"].update(size=1, max_overflow=0, timeout_seconds=1)
    async with AsyncExitStack() as stack:
        dbs = []
        connections = set()
        for machine in (817, 818):
            values["snowflake_machine_id"] = machine
            db = SessionProvider(DatabaseSettings.model_validate(values))
            await stack.enter_async_context(verified_lifespan(db.lifespan(), checkout))
            stack.enter_context(db.scope(account_id="1"))
            async with db.transaction() as session:
                connections.add((await session.execute(select(func.connection_id()))).scalar_one())
            dbs.append(db)
        assert len(connections) == 2
        yield tuple(dbs)


async def test_concurrent_open_send_rollback_and_private_history(database, monkeypatch):
    notify = AsyncMock()
    enabled = {1, 2, 3}

    def services(uid):
        session = SimpleNamespace(account_id=str(uid), domain="admin", realm=SecurityRealm.ACCOUNT)
        access = ImConversationAccessServiceImpl()
        access.database = database
        access.security = SimpleNamespace(require=lambda: session)
        access.users = SimpleNamespace(
            get_user_map=AsyncMock(
                side_effect=lambda ids: {
                    n: SimpleNamespace(id=n, nickname=str(n), status=1) for n in ids
                }
            )
        )
        access.permissions = SimpleNamespace(
            has_any_permissions=AsyncMock(side_effect=lambda n, code: n in enabled),
            can_view_current_user=AsyncMock(return_value=True),
        )
        access.conversations = ImConversationMapper()
        access.participants = ImParticipantMapper()
        access.messages = ImMessageMapper()
        for mapper in (access.conversations, access.participants, access.messages):
            mapper.session_provider = database
        access.paginator = DataPaginator(ConfigFactory.build(PageSettings, "page"))
        service = ImMessageServiceImpl()
        service.access = access
        service.database = database
        service.security = access.security
        service.conversations = access.conversations
        service.messages = access.messages
        service.realtime = SimpleNamespace(notify_committed=notify)
        return service

    a, b, c = map(services, (1, 2, 3))

    async def execute(uid, task):
        with database.scope(account_id=str(uid)):
            return await task

    # 两次初查都看到空结果，随后让唯一约束裁决两个独立事务。
    barrier = asyncio.Barrier(2)

    def wait_for_peer(original):
        async def lookup(key):
            row = await original(key)
            if row is None:
                await asyncio.wait_for(barrier.wait(), 5)
            return row

        return lookup

    with monkeypatch.context() as changes:
        for side in (a, b):
            changes.setattr(
                side.conversations, "for_scope", wait_for_peer(side.conversations.for_scope)
            )
        x, y = await asyncio.gather(
            execute(1, a.access.open_direct(2)), execute(2, b.access.open_direct(1))
        )
    assert x.conversation_id == y.conversation_id and x.last_seq == "0"
    cid = x.conversation_id
    assert (await execute(2, b.access.page(PageQuery()))).total == 0

    def request(text="  ✉\n", key=None, conversation=cid):
        return SendMessageReqVO(
            conversationId=conversation, requestId=str(uuid4()) if key is None else key, text=text
        )

    first = request()
    pair = await asyncio.gather(*(execute(1, a.send(first)) for _ in range(2)))
    assert pair[0] == pair[1] and pair[0].seq == "1" and notify.await_count == 1
    assert await execute(1, a.send_result(first.request_id)) == pair[0]
    assert await execute(3, c.send_result(first.request_id)) is None
    with pytest.raises(ServiceException) as conflict:
        await execute(1, a.send(request("✉", first.request_id)))
    assert conflict.value.error_code is ErrorCodeConstants.REQUEST_ID_CONFLICT
    second = await execute(2, b.send(first))
    assert second.seq == "2"
    with pytest.raises(ServiceException) as denied:
        await execute(3, c.send(request()))
    assert denied.value.error_code is ErrorCodeConstants.CONVERSATION_UNAVAILABLE
    with monkeypatch.context() as changes:
        changes.setattr(database, "after_commit", fail_registration)
        with pytest.raises(RuntimeError, match="rollback"):
            await execute(1, a.send(request()))
    assert notify.await_count == 2
    # 不同会话共用一键，失败方的水位修改也必须回滚。
    other = await execute(1, a.access.open_direct(3))
    key = str(uuid4())
    raced = await asyncio.gather(
        execute(1, a.send(request(key=key))),
        execute(1, a.send(request(key=key, conversation=other.conversation_id))),
        return_exceptions=True,
    )
    failures = [v for v in raced if isinstance(v, ServiceException)]
    assert len(failures) == 1 and failures[0].error_code is ErrorCodeConstants.REQUEST_ID_CONFLICT
    assert notify.await_count == 3
    page = await execute(1, a.access.page(PageQuery()))
    assert sum(int(item.last_seq) for item in page.items) == 3
    for side in (a, b, a):
        await execute(int(side.security.require().account_id), side.send(request()))
    batch = await execute(2, b.history(MessageListReqVO(conversationId=cid, afterSeq="0", limit=2)))
    assert [item.seq for item in batch.items] == ["1", "2"]
    assert batch.items[0].text == first.text and batch.items[0].create_time == pair[0].create_time
    older = await execute(
        2, b.history(MessageListReqVO(conversationId=cid, beforeSeq="4", limit=2))
    )
    assert [item.seq for item in older.items] == ["2", "3"]
    assert await execute(2, b.access.delivery_targets(conversation_id=int(cid), seq=1)) == (1, 2)
    enabled.remove(2)
    assert await execute(1, a.access.delivery_targets(conversation_id=int(cid), seq=1)) is None
    assert all(
        item.conversation_id != cid
        for item in (await execute(1, a.access.page(PageQuery(page=1, page_size=1)))).items
    )
    with pytest.raises(ServiceException):
        await execute(1, a.send_result(first.request_id))
    with pytest.raises(ServiceException):
        await execute(2, b.history(MessageListReqVO(conversationId=cid)))
    notify.side_effect = DatabaseException()
    committed = await execute(1, a.send(request(conversation=other.conversation_id)))
    assert await execute(1, a.send_result(committed.request_id)) == committed


def fail_registration(*args, **kwargs):
    raise RuntimeError("rollback")


async def test_concurrent_config_saves_keep_dispatch_number(database, monkeypatch):
    def lookup(key):
        assert key is SessionProvider
        return database

    monkeypatch.setattr(ApplicationContext, "lookup", lookup)
    service = ImConfigServiceImpl()
    service.configs = ImConfigMapper()
    service.configs.session_provider = database
    service.dispatch = make_desk(database)[0]("admin", 1).dispatch
    initial = {"assignmentMode": "claim", "maxConcurrentPerAgent": 3, "version": 1}
    assert (await service.get_config()).to_response() == initial
    await service.configs.update_by_condition({"dispatch_no": 17}, ImConfigDO.id == 10500000020001)

    requests = [
        ImConfigSaveReqVO(assignmentMode="claim", maxConcurrentPerAgent=1, version=1),
        ImConfigSaveReqVO(assignmentMode="auto", maxConcurrentPerAgent=100, version=1),
    ]
    results = await asyncio.gather(
        *(service.save_config(req) for req in requests), return_exceptions=True
    )
    assert results.count(None) == 1
    conflict = results[1 - results.index(None)]
    assert isinstance(conflict, ServiceException)
    assert conflict.error_code is ErrorCodeConstants.CONFIG_CONFLICT
    winner = requests[results.index(None)]
    assert (await service.get_config()).to_response() == winner.to_response() | {"version": 2}
    assert (await service.configs.get_config()).dispatch_no == 17


@pytest.fixture
def desk(database):
    return make_desk(database)


def make_desk(database):
    eligible = {1, 2, 3}
    staff = {1, 2}

    def mapper(cls):
        value = cls()
        value.session_provider = database
        return value

    def make(domain, uid, *, real_eligibility=False):
        access = ServiceAccess()
        access.database = database

        async def execute(source, callback, *, capability):
            assert (source, capability) == ("module_im", "im.service.dispatch")
            return await callback()

        access.execution = SimpleNamespace(run_workload=execute)
        access.permissions = PermissionApiImpl()
        access.permissions.revisions = AuthorizationRevisionServiceImpl()
        access.permissions.revisions.database = database
        access.security = SimpleNamespace(
            require=lambda: SimpleNamespace(
                domain=domain,
                account_id=str(uid),
                family_id=f"family{uid}",
                realm=SecurityRealm.ACCOUNT,
            )
        )
        access.tags = SimpleNamespace(family_tag=lambda family: family)
        if not real_eligibility:
            access.eligibility = AsyncMock(
                side_effect=lambda n: (1, f"Agent {n}" if n in staff else None)
            )
        access.members = SimpleNamespace(
            eligible_service_ids=AsyncMock(side_effect=lambda ids: eligible.intersection(ids))
        )
        access.agents = mapper(ImAgentStateMapper)
        access.sessions = mapper(ImServiceSessionMapper)
        timeline = ServiceTimeline()
        timeline.access = access
        timeline.database = database
        timeline.conversations = mapper(ImConversationMapper)
        timeline.events = mapper(ImServiceEventMapper)
        timeline.messages = mapper(ImMessageMapper)
        timeline.notifier = Mock()
        dispatch = ServiceDispatch()
        dispatch.database = database
        dispatch.access = access
        dispatch.timeline = timeline
        dispatch.configs = mapper(ImConfigMapper)
        dispatch.receptions = mapper(ImReceptionMapper)
        dispatch.participants = mapper(ImParticipantMapper)
        bench = ServiceWorkbench()
        bench.dispatch = dispatch
        bench.database = database
        bench.timeline = timeline
        bench.access = access
        return bench

    return make, eligible, staff


def transition(row, lease=1):
    return ActionReqVO(
        conversationId=str(row.conversation_id),
        expectedVersion=row.version,
        leaseVersion=lease,
        requestId=str(uuid4()),
    )


async def test_service_queue_claim_two_mysql_connections_and_rollback(database, desk, monkeypatch):
    make, _, _ = desk
    a, b = make("admin", 1), make("admin", 2)
    members = [make("member", i) for i in (1, 2, 3)]

    async def run(uid, task):
        with database.scope(account_id=str(uid)):
            return await task

    req = EnterReqVO(requestId=str(uuid4()), expectedVersion=0, text="留言")
    one, two = await asyncio.gather(*(run(1, members[0].enter(req)) for _ in range(2)))
    assert one == two and one.message.seq == "2"
    first = await run(1, members[0].current())
    assert first.ahead_count == 0 and not first.has_online_agent
    with database.scope(account_id="1"), pytest.raises(ServiceException) as duplicate:
        await members[0].enter(
            EnterReqVO(requestId=str(uuid4()), expectedVersion=0, text="另一窗口")
        )
    assert duplicate.value.error_code is ErrorCodeConstants.STATE_CONFLICT
    second = await run(2, members[1].enter(req))
    assert (await run(2, members[1].current())).ahead_count == 1
    await run(1, a.dispatch.online(0))
    await run(2, b.dispatch.online(0))
    with pytest.raises(ServiceException) as skipped:
        await run(1, a.dispatch.handle(transition(second), "claim"))
    assert skipped.value.error_code is ErrorCodeConstants.NOT_HEAD
    with pytest.raises(ServiceException) as hidden:
        await run(1, a.timeline.history(MessageListReqVO(conversationId=first.conversation_id)))
    assert hidden.value.error_code is ErrorCodeConstants.CONVERSATION_UNAVAILABLE

    # 两个独立受管会话先持有各自连接，再同时竞争配置锁。
    barrier = asyncio.Barrier(2)
    third = await run(3, members[2].enter(req))
    connections = set()
    lock = ImConfigMapper.lock

    async def synchronized(mapper):
        # CONNECTION_ID() 不读业务表，不建立 MVCC 读视图。
        result = await mapper.read_from_primary(select(func.connection_id()))
        connections.add(result.scalar_one())
        await asyncio.wait_for(barrier.wait(), 5)
        return await lock(mapper)

    async def race(uid, agent, row):
        with database.scope(account_id=str(uid)):
            return await agent.dispatch.handle(transition(row), "claim")

    monkeypatch.setattr(ImConfigMapper, "lock", synchronized)

    pair = await asyncio.gather(race(1, a, first), race(2, b, first), return_exceptions=True)
    assert len(connections) == 2
    connections.clear()
    failures = [v for v in pair if isinstance(v, ServiceException)]
    assert len(failures) == 1 and failures[0].error_code is ErrorCodeConstants.STATE_CONFLICT
    winner = 1 if pair[1] is failures[0] else 2
    agent = (a, b)[winner - 1]
    assert (await run(2, members[1].current())).ahead_count == 0
    with database.scope(account_id="1"):
        await agent.dispatch.configs.update_by_condition(
            {"max_concurrent_per_agent": 2}, ImConfigDO.id == 10500000020001
        )
    pair = await asyncio.gather(
        race(winner, agent, second), race(winner, agent, third), return_exceptions=True
    )
    monkeypatch.setattr(ImConfigMapper, "lock", lock)
    assert len(connections) == 2
    with database.scope(account_id=str(winner)):
        assert len(await agent.access.sessions.active(winner)) == 2
        assert sum(isinstance(v, ServiceException) for v in pair) == 1
        with pytest.raises(ServiceException) as full:
            await agent.dispatch.handle(transition(third), "claim")
        assert full.value.error_code is ErrorCodeConstants.AGENT_UNAVAILABLE
        assert await agent.dispatch.receptions.count() == 2
        await agent.dispatch.offline(1)
        assert (await agent.access.sessions.head()).conversation_id == int(one.conversation_id)
        assert await agent.dispatch.receptions.count() == 2
        await agent.dispatch.online(1)
        current = await agent.access.sessions.head()
        version = current.version
        agent.timeline.notifier.register.side_effect = RuntimeError("rollback")
        with pytest.raises(RuntimeError, match="rollback"):
            await agent.dispatch.handle(transition(current, 2), "claim")
        assert await agent.dispatch.receptions.count() == 2
        assert (await agent.access.sessions.head()).version == version


async def test_service_rounds_cross_domain_leases_and_retention(database, desk):
    make, eligible, staff = desk
    m = make("member", 1)
    agent = make("admin", 1)
    other = make("admin", 2)
    first = EnterReqVO(expectedVersion=0, requestId=str(uuid4()), text="首条")
    with database.scope(account_id="1"):
        entered = await m.enter(first)
        cid = entered.conversation_id
        await agent.dispatch.online(0)
        await agent.dispatch.heartbeat(1)
        claimed = await agent.dispatch.handle(transition(entered), "claim")
        assert await m.enter(first) == entered
        with pytest.raises(ServiceException) as stale:
            await m.timeline.send(
                ServiceSendReqVO(
                    conversationId=cid, requestId=str(uuid4()), expectedVersion=1, text="stale"
                )
            )
        assert stale.value.error_code is ErrorCodeConstants.STATE_CONFLICT
        # 同号会员、员工使用相同请求键，不得混查两域回执。
        reply = ReplyReqVO(
            conversationId=cid,
            expectedVersion=2,
            leaseVersion=1,
            requestId=first.request_id,
            text="回复",
        )
        receipt = await agent.timeline.send(reply)
        assert (await m.timeline.send_result(first.request_id)).seq == "2"
        assert (await agent.timeline.send_result(first.request_id)).seq == receipt.seq == "4"
        with pytest.raises(ServiceException) as conflict:
            await m.timeline.send(
                ServiceSendReqVO(
                    conversationId=cid,
                    requestId=first.request_id,
                    expectedVersion=2,
                    text=first.text,
                )
            )
        assert conflict.value.error_code is ErrorCodeConstants.REQUEST_ID_CONFLICT
        ended = await agent.dispatch.handle(transition(claimed), "end")
        assert await agent.timeline.action_result(ended.request_id) == ended
        with pytest.raises(ServiceException):
            await agent.timeline.send_result(first.request_id)
        returned = await m.enter(
            EnterReqVO(expectedVersion=ended.version, requestId=str(uuid4()), text="重进")
        )
        assert returned.conversation_id == cid and returned.message.seq == "7"
    with database.scope(account_id="2"):
        await other.dispatch.online(0)
        await other.dispatch.handle(transition(returned), "claim")
        hist = await other.timeline.history(MessageListReqVO(conversationId=cid))
        assert [int(item.seq) for item in hist.items] == list(range(1, 9))
        assert [v.event_type for v in hist.items if v.kind == "system"] == [
            "enter",
            "claim",
            "end",
            "reenter",
            "claim",
        ]
        assert hist.items[3].sender_name == "Agent 1"
        page = await other.timeline.history(
            MessageListReqVO(conversationId=cid, beforeSeq="7", limit=3)
        )
        assert [v.seq for v in page.items] == ["4", "5", "6"]
        assert page.items[0].sender_name == "Agent 1"
        staff.remove(2)
        assert await other.dispatch.recover() == 1
    with database.scope(account_id="1"):
        state = await m.current()
        await agent.dispatch.handle(transition(state), "claim")
        await agent.dispatch.online(1)
        with pytest.raises(ServiceException):
            await agent.dispatch.offline(1)
        async with database.transaction():
            slot = await agent.access.agents.find(1, lock=True)
            slot.lease_until -= timedelta(seconds=91)
        with pytest.raises(ServiceException) as late:
            await agent.dispatch.heartbeat(2)
        assert late.value.error_code is ErrorCodeConstants.LEASE_EXPIRED
        assert await agent.dispatch.recover() == 1
        eligible.remove(1)
        assert await agent.dispatch.sweep() == 1
        with pytest.raises(ServiceException):
            await m.timeline.history(MessageListReqVO(conversationId=cid))
        provider = ImMemberRetention()
        provider.dispatch = agent.dispatch
        assert await provider.purge_member_messages([1], 1) == 3
        assert await provider.purge_member_messages([1], 1) == 0
        assert await agent.dispatch.receptions.count() == 3
        records = await m.timeline.events.select_list()
        assert len(records) == 9
        assert all(row.from_name is None and row.to_name is None for row in records)


async def test_service_concurrent_text_and_end_share_a_continuous_paged_timeline(database, desk):
    make, _, _ = desk
    member, agent = make("member", 1), make("admin", 2)
    with database.scope(account_id="1"):
        entered = await member.enter(
            EnterReqVO(expectedVersion=0, requestId=str(uuid4()), text="咨询")
        )
    cid = entered.conversation_id
    with database.scope(account_id="2"):
        await agent.dispatch.online(0)
        claimed = await agent.dispatch.handle(transition(entered), "claim")

    async def send():
        with database.scope(account_id="1"):
            return await member.timeline.send(
                ServiceSendReqVO(
                    conversationId=cid,
                    expectedVersion=claimed.version,
                    requestId=str(uuid4()),
                    text="补充",
                )
            )

    async def end():
        with database.scope(account_id="2"):
            return await agent.dispatch.handle(transition(claimed), "end")

    for _ in range(10):
        await asyncio.gather(*(send() for _ in range(5)))
    results = await asyncio.gather(send(), end(), send(), return_exceptions=True)
    assert results[1].action == "end"
    committed = 0
    for result in (results[0], results[2]):
        if isinstance(result, ServiceException):
            assert result.error_code is ErrorCodeConstants.STATE_CONFLICT
        else:
            assert int(result.seq) in (54, 55)
            committed += 1
    with database.scope(account_id="1"):
        last = await member.timeline.history(MessageListReqVO(conversationId=cid))
        assert len(last.items) == 50 and last.items[-1].event_type == "end"
        assert int(last.last_seq) == 54 + committed
        first = await member.timeline.history(
            MessageListReqVO(conversationId=cid, beforeSeq=last.items[0].seq)
        )
        assert [int(v.seq) for v in first.items + last.items] == list(
            range(1, int(last.last_seq) + 1)
        )
        final = await member.timeline.history(
            MessageListReqVO(conversationId=cid, afterSeq=last.items[-2].seq)
        )
        assert final.items == last.items[-1:]


async def test_recovery_rechecks_renewal_committed_after_expiry_scan(pair, monkeypatch):
    one, two = pair
    make = make_desk(one)[0]
    agent = make("admin", 1).dispatch
    sweep = make_desk(two)[0]("admin", 1).dispatch
    await agent.online(0)
    member = make("member", 1)
    entered = await member.enter(EnterReqVO(requestId=str(uuid4()), expectedVersion=0, text="hi"))
    claimed = await agent.handle(transition(entered), "claim")
    expiry = (await agent.access.agents.find(1)).lease_until
    clock = expiry - timedelta(seconds=8)
    monkeypatch.setattr("module_im.service.desk.dispatch.now", lambda: clock)
    monkeypatch.setattr("module_im.service.desk.access.now", lambda: clock)
    # 续租已更新席位、尚未提交。第二条连接越过旧到期点，读到旧的过期候选。
    async with one.transaction():
        await agent.heartbeat(1)
        clock = expiry + timedelta(seconds=1)
        candidates = await sweep.access.agents.accepting(0, 100, expired_at=clock)
        assert [row.agent_id for row in candidates] == [1]
    monkeypatch.setattr(sweep.access.agents, "accepting", AsyncMock(side_effect=[candidates, []]))
    assert await sweep.recover(expired_only=True) == 0
    state = await member.current()
    assert state.state == "serving" and state.version == claimed.version
    assert (await sweep.access.agents.find(1)).lease_until > clock


async def test_member_close_sees_claim_committed_after_repeatable_read_snapshot(pair):
    one, two = pair
    member = make_desk(one)[0]("member", 1)
    agent = make_desk(two)[0]("admin", 2)
    await agent.dispatch.online(0)
    entered = await member.enter(EnterReqVO(requestId=str(uuid4()), expectedVersion=0, text="hi"))
    provider = ImMemberRetention()
    provider.dispatch = member.dispatch
    async with one.transaction():
        assert await member.dispatch.receptions.count() == 0
        claimed = await agent.dispatch.handle(transition(entered), "claim")
        # 会员旧快照中确实还没有接待段和领取事件。
        assert await member.dispatch.receptions.count() == 0
        assert await member.timeline.events.count() == 1
        await provider.close_member(1)
        await provider.close_member(1)
    state = await member.current()
    assert state.state == "ended" and state.version == claimed.version + 1
    (segment,) = await member.dispatch.receptions.select_list()
    assert segment.ended_at is not None and segment.end_reason == "member_unavailable"
    closed = await member.timeline.events.at_version(int(entered.conversation_id), state.version)
    assert closed.from_reception_id == segment.id and closed.from_name == "Agent 2"
    assert await member.timeline.events.count() == 3


async def test_one_connection_pools_do_not_borrow_during_online_claim_and_heartbeat(
    pair, monkeypatch
):
    uid = 10100000010001
    agents = []
    for db in pair:
        bench = make_desk(db)[0]("admin", uid, real_eligibility=True)
        access = bench.access
        access.users = AdminUserApiImpl()
        access.users.users = AdminUserMapper()
        access.users.users.session_provider = db
        policy = SystemAccessPolicyServiceImpl()
        policy.settings = SimpleNamespace(owner_user_id=str(uid))
        access.permissions.permission_service = PermissionServiceImpl()
        access.permissions.permission_service.access_policy = policy

        async def isolated(source, callback, *, capability, domain, database=db):
            assert (source, capability, domain) == ("module_im", "im.service.eligibility", "admin")

            async def invoke():
                with database.scope(account_id=str(uid)):
                    return await callback()

            return await asyncio.create_task(invoke(), context=Context())

        access.execution = SimpleNamespace(run_workload=isolated)
        agents.append(bench.dispatch)
    # 空库种子中的管理员默认停用，只在本用例专属库启用。
    await agents[0].access.users.users.update_by_condition({"status": 1}, AdminUserDO.id == uid)
    member = make_desk(pair[0])[0]("member", 1)
    entered = await member.enter(EnterReqVO(requestId=str(uuid4()), expectedVersion=0, text="hi"))
    assert (await agents[0].online(0)).lease_version == 1
    barrier = asyncio.Barrier(2)
    lock = ImConfigMapper.lock

    async def concurrent(mapper):
        await asyncio.wait_for(barrier.wait(), 4)
        return await lock(mapper)

    with monkeypatch.context() as patch:
        patch.setattr(ImConfigMapper, "lock", concurrent)
        results = await asyncio.gather(
            *(a.handle(transition(entered), "claim") for a in agents), return_exceptions=True
        )
    assert (
        sum(
            isinstance(r, ServiceException) and r.error_code is ErrorCodeConstants.STATE_CONFLICT
            for r in results
        )
        == 1
    )
    beats = await asyncio.gather(*(a.heartbeat(1) for a in agents))
    assert all(beat.accepting and beat.active_count == 1 for beat in beats)
    # 预检通过后、锁席位前，另一条连接提交了授权变更。
    original = agents[0].access.agents.find

    async def changed(*args, **kwargs):
        async with pair[1].transaction() as session:
            await session.execute(
                update(AuthorizationRevisionDO)
                .where(AuthorizationRevisionDO.id == 1)
                .values(revision=2)
            )
        return await original(*args, **kwargs)

    monkeypatch.setattr(agents[0].access.agents, "find", changed)
    with pytest.raises(ServiceException) as stale:
        await agents[0].heartbeat(1)
    assert stale.value.error_code is ErrorCodeConstants.AGENT_UNAVAILABLE


async def test_same_agent_action_and_reply_cannot_commit_same_key_across_sessions(
    pair, monkeypatch
):
    one, two = pair
    make = make_desk(one)[0]
    a = make("admin", 1)
    b = make_desk(two)[0]("admin", 1)
    await a.dispatch.online(0)
    rows = []
    for uid in (1, 2):
        entered = await make("member", uid).enter(
            EnterReqVO(requestId=str(uuid4()), expectedVersion=0, text="hi")
        )
        rows.append(await a.dispatch.handle(transition(entered), "claim"))
    ending = transition(rows[0])
    reply = ReplyReqVO(
        conversationId=rows[1].conversation_id,
        leaseVersion=1,
        expectedVersion=rows[1].version,
        requestId=ending.request_id,
        text="reply",
    )
    # 两边都已锁定各自状态行，先暂停动作到查重完成，回复若没锁席位就会先写入另一张表。
    checked = asyncio.Event()
    reached = asyncio.Event()
    check = a.timeline.messages.service_request
    find = b.access.agents.find

    async def pause(*args):
        result = await check(*args)
        checked.set()
        await asyncio.wait_for(reached.wait(), 4)
        return result

    async def observe(*args, lock=False):
        if lock:
            reached.set()
        return await find(*args, lock=lock)

    async def send():
        await asyncio.wait_for(checked.wait(), 4)
        try:
            return await b.timeline.send(reply)
        finally:
            reached.set()

    with monkeypatch.context() as patch:
        patch.setattr(a.timeline.messages, "service_request", pause)
        patch.setattr(b.access.agents, "find", observe)
        result, denied = await asyncio.gather(
            a.dispatch.handle(ending, "end"), send(), return_exceptions=True
        )
    assert result.action == "end"
    assert (
        isinstance(denied, ServiceException)
        and denied.error_code is ErrorCodeConstants.REQUEST_ID_CONFLICT
    )
    assert await a.timeline.action_result(ending.request_id) == result
    assert await b.timeline.send_result(ending.request_id) is None


async def test_waiting_entry_refreshes_online_seats_without_member_data(database, desk):
    make, _, _ = desk
    member = make("member", 1)
    a, b = (make("admin", i).dispatch for i in (1, 2))
    notifier = ServiceNotifier()
    notifier.database = database
    notifier.settings = SimpleNamespace(ws_mode="direct")
    notifier.sessions = member.access.sessions
    notifier.agents = member.access.agents
    notifier.members = member.access.members

    async def execute(source, callback, *args, capability):
        assert (source, capability) == ("module_im", "im.service.dispatch")
        return await callback(*args)

    notifier.security = SimpleNamespace(run_workload=execute)
    notifier._send = AsyncMock()
    member.timeline.notifier = notifier

    def notifications():
        return [
            (account, message.type, message.payload)
            for (domain, account, message), _ in notifier._send.await_args_list
            if domain == "admin"
        ]

    with database.scope(account_id="1"):
        await a.online(0)
        await b.online(0)
        first = await member.enter(inquiry())
        assert notifications() == [(1, "im-service-refresh", {}), (2, "im-service-refresh", {})]
        claimed = await a.handle(transition(first), "claim")
        ended = await a.handle(transition(claimed), "end")
        async with database.transaction():
            other = await b.access.agents.find(2, lock=True)
            other.lease_until -= timedelta(minutes=2)
        notifier._send.reset_mock()
        req = inquiry(ended.version)
        again = await member.enter(req)
        assert (again.conversation_id, again.version) == (first.conversation_id, 4)
        assert await member.enter(req) == again
        assert notifications() == [(1, "im-service-refresh", {})]
        assert notifier._send.await_count == 3  # 会员收刷新和水位，客服只收空刷新。


async def test_after_commit_failure_returns_claim_and_end_receipts(database, desk):
    make, _, _ = desk
    member, agent = make("member", 1), make("admin", 2)

    async def failure():
        raise RuntimeError("after commit")

    def notify(*args, **kwargs):
        database.after_commit(failure, required=True, name="im-service")

    with database.scope(account_id="1"):
        state = await member.enter(EnterReqVO(requestId=str(uuid4()), expectedVersion=0, text="hi"))
    with database.scope(account_id="2"):
        await agent.dispatch.online(0)
        agent.timeline.notifier.register.side_effect = notify
        for action in ("claim", "end"):
            request = transition(state)
            state = await agent.dispatch.handle(request, action)
            assert state.action == action
            assert state == await agent.timeline.action_result(request.request_id)


def inquiry(version=0):
    return EnterReqVO(requestId=str(uuid4()), expectedVersion=version, text="咨询")


def transfer(row, target):
    return TransferReqVO(
        conversationId=row.conversation_id,
        expectedVersion=row.version,
        requestId=str(uuid4()),
        leaseVersion=1,
        targetAgentId=str(target),
    )


async def configure(dispatch, mode, limit):
    service = ImConfigServiceImpl()
    service.dispatch = dispatch
    service.configs = dispatch.configs
    version = (await service.get_config()).version
    await service.save_config(
        ImConfigSaveReqVO(assignmentMode=mode, maxConcurrentPerAgent=limit, version=version)
    )


async def assert_timeline(member, cid):
    history = await member.timeline.history(MessageListReqVO(conversationId=cid))
    assert [int(item.seq) for item in history.items] == list(range(1, int(history.last_seq) + 1))
    events = [item for item in history.items if item.kind == "system"]
    assert len(events) == history.version
    rows = [
        r for r in await member.dispatch.receptions.select_list() if str(r.conversation_id) == cid
    ]
    assert all(r.receiver_type == "human" for r in rows)
    for n in {r.round_no for r in rows}:
        assert sum(r.ended_at is None and r.round_no == n for r in rows) <= 1
    return events


async def test_auto_queue_switches_capacity_and_lease_recovery(database, desk, monkeypatch):
    monkeypatch.setattr(ApplicationContext, "lookup", lambda key: database)
    make, eligible, staff = desk
    eligible.update({4, 5, 6})
    a, b = (make("admin", i).dispatch for i in (1, 2))
    members = [make("member", i) for i in range(1, 7)]
    with database.scope(account_id="1"):
        await configure(a, "auto", 2)
        req = inquiry()
        first = await members[0].enter(req)
        no_one = await members[0].current()
        assert (no_one.has_online_agent, no_one.ahead_count) == (False, 0)
        await a.online(0)
        assert await members[0].enter(req) == first
        assert (await members[0].current()).agent_name == "Agent 1"
        for m in members[1:4]:
            await m.enter(inquiry())
        assert (await members[1].current()).agent_name == "Agent 1"
        three, four = await members[2].current(), await members[3].current()
        assert three.has_online_agent and (three.ahead_count, four.ahead_count) == (0, 1)
        with pytest.raises(ServiceException) as claim:
            await a.handle(transition(three), "claim")
        assert claim.value.error_code is ErrorCodeConstants.NOT_HEAD
        await configure(a, "auto", 1)
        assert len(await a.access.sessions.active(1)) == 2
        await a.handle(transition(await members[0].current()), "end")
        assert (await members[2].current()).state == "waiting"
        await configure(a, "claim", 2)
        await b.online(0)
        await b.heartbeat(1)
        await b.sweep()
        assert (await members[2].current()).state == "waiting"
        claimed = await b.handle(transition(three), "claim")
        assert (await b.access.agents.find(2)).last_assigned_no == 7
        await configure(a, "auto", 2)
        assert (await members[3].current()).agent_name == "Agent 1"
        await members[4].enter(inquiry())
        assert (await members[4].current()).agent_name == "Agent 2"
        await members[5].enter(inquiry())
        await b.handle(transition(claimed), "end")
        assert (await members[5].current()).agent_name == "Agent 2"
        await configure(a, "auto", 3)
        await a.offline(1)
        assert (await members[1].current()).agent_name == "Agent 2"
        assert (await a.access.sessions.head()).queue_no == 6
        await a.online(1)
        assert (await members[3].current()).agent_name == "Agent 1"
        staff.remove(1)
        assert await a.recover() == 1
        assert (await members[3].current()).state == "waiting"
        await b.handle(transition(await members[5].current()), "end")
        assert (await members[3].current()).agent_name == "Agent 2"
        for m in members:
            await assert_timeline(m, (await m.current()).conversation_id)


async def test_auto_schedulers_compete_for_last_slot_with_early_snapshot(pair, monkeypatch):
    make, _, _ = make_desk(pair[0])
    first = make("admin", 1).dispatch
    second = make_desk(pair[1])[0]("admin", 1).dispatch
    await first.online(0)
    members = [make("member", n) for n in (1, 2)]
    for member in members:
        await member.enter(inquiry())
    await first.configs.update_by_condition(
        {"assignment_mode": "auto", "max_concurrent_per_agent": 1},
        ImConfigDO.id == 10500000020001,
    )
    # 两个调度都在拿配置锁之前建立零负载的 RR 快照。
    barrier = asyncio.Barrier(2)
    lock = ImConfigMapper.lock
    started = set()

    async def early_snapshot(configs):
        if configs not in started:
            started.add(configs)
            dispatch = first if configs is first.configs else second
            assert await dispatch.receptions.count() == 0
            await barrier.wait()
        return await lock(configs)

    monkeypatch.setattr(ImConfigMapper, "lock", early_snapshot)
    await asyncio.wait_for(asyncio.gather(first.distribute(), second.distribute()), 12)
    assert [(await m.current()).state for m in members] == ["serving", "waiting"]
    assert await first.receptions.count() == 1


@pytest.mark.parametrize("action", ["claim", "transfer"])
async def test_last_slot_taken_after_manual_action_snapshot(pair, action):
    make, _, _ = make_desk(pair[0])
    a, b = make("admin", 1).dispatch, make("admin", 2).dispatch
    await a.configs.update_by_condition(
        {"max_concurrent_per_agent": 1}, ImConfigDO.id == 10500000020001
    )
    await a.online(0)
    await b.online(0)
    first = await make("member", 1).enter(inquiry())
    second = await make("member", 2).enter(inquiry())
    if action == "transfer":
        request = transfer(await a.handle(transition(first), "claim"), 2)
        head = second
    else:
        request = transition(second)
        head = first
    other = make_desk(pair[1])[0]("admin", 2).dispatch
    with pytest.raises(ServiceException) as rejected:
        async with pair[0].transaction():
            assert not await a.access.sessions.active(2)
            await other.handle(transition(head), "claim")
            assert not await a.access.sessions.active(2)
            actor = a if action == "transfer" else b
            await actor.handle(request, action)
    assert rejected.value.error_code is ErrorCodeConstants.AGENT_UNAVAILABLE
    assert len(await b.access.sessions.active(2)) == 1


async def test_auto_restart_two_one_connection_schedulers_and_invalid_head(pair, monkeypatch):
    make, eligible, _ = make_desk(pair[0])
    other, eligible2, _ = make_desk(pair[1])
    a, b = make("admin", 1).dispatch, other("admin", 2).dispatch
    await b.online(0)
    await a.online(0)
    eligible.update({4, 5})
    eligible2.update({4, 5})
    members = [make("member", i) for i in range(1, 6)]
    for m in members:
        await m.enter(inquiry())
    eligible.remove(1)
    eligible2.remove(1)
    # 模拟切到自动后进程在提交和回调之间退出。
    await a.configs.update_by_condition(
        {"assignment_mode": "auto"}, ImConfigDO.id == 10500000020001
    )
    barrier = asyncio.Barrier(2)
    original = ServiceDispatch._profiles

    async def both(self):
        profiles = await original(self)
        await asyncio.wait_for(barrier.wait(), 4)
        return profiles

    with monkeypatch.context() as patch:
        patch.setattr(ServiceDispatch, "_profiles", both)
        await asyncio.wait_for(asyncio.gather(a.distribute(), b.distribute()), 12)
    assert (await a.access.sessions.head()) is None
    assert [(await m.current()).agent_name for m in members[1:]] == [
        "Agent 1",
        "Agent 2",
        "Agent 1",
        "Agent 2",
    ]
    assert (await a.configs.get_config()).dispatch_no == 9
    assert await a.receptions.count() == 4
    for m in members[1:]:
        events = await assert_timeline(m, (await m.current()).conversation_id)
        assert [e.event_type for e in events] == ["enter", "auto"]
    # 同负载时从未接手优先于接过又结束的客服。
    for m, d in zip(members[1:], (a, b, a, b), strict=True):
        await d.handle(transition(await m.current()), "end")
    await b.access.agents.update_by_condition(
        {"last_assigned_no": None}, ImAgentStateDO.agent_id == 2
    )
    await members[1].enter(inquiry(3))
    assert (await members[1].current()).agent_name == "Agent 2"


async def test_service_replay_checks_original_message_version_across_rounds(database, desk):
    make, _, _ = desk
    member = make("member", 1)
    a, b = make("admin", 1), make("admin", 2)
    with database.scope(account_id="1"):
        await a.dispatch.online(0)
        await b.dispatch.online(0)
        claimed = await a.dispatch.handle(transition(await member.enter(inquiry())), "claim")
        cid = claimed.conversation_id
        request = ServiceSendReqVO(
            conversationId=cid,
            requestId=str(uuid4()),
            expectedVersion=claimed.version,
            text="确认时间",
        )
        first = await member.timeline.send(request)
        assert first.seq == "4"
        reply = ReplyReqVO(
            conversationId=cid,
            requestId=str(uuid4()),
            expectedVersion=claimed.version,
            leaseVersion=1,
            text="正在核对",
        )
        answer = await a.timeline.send(reply)
        assert await a.timeline.send(reply) == answer
        handed = await a.dispatch.handle(transfer(claimed, 2), "transfer")
        # 已换接待段，原参数的迟到重试仍应命中原回执。
        assert await member.timeline.send(request) == first
        await member.timeline.send(
            request.model_copy(
                update={"request_id": str(uuid4()), "expected_version": handed.version}
            )
        )
        ended = await b.dispatch.handle(transition(handed), "end")
        again = await member.enter(inquiry(ended.version))
        current = await a.dispatch.handle(transition(again), "claim")
        assert (await member.current()).last_seq == "11"
        for sender, original, version in (
            (member, request, current.version),
            (member, request, handed.version),
            (a, reply, current.version),
        ):
            with pytest.raises(ServiceException) as conflict:
                await sender.timeline.send(
                    original.model_copy(update={"expected_version": version})
                )
            assert conflict.value.error_code is ErrorCodeConstants.REQUEST_ID_CONFLICT
        assert (await member.current()).last_seq == "11"
        assert await member.timeline.send_result(request.request_id) == first
        assert await a.timeline.send_result(reply.request_id) == answer


async def test_transfer_full_rollback_replay_lost_hint_and_old_window(database, desk, monkeypatch):
    monkeypatch.setattr(ApplicationContext, "lookup", lambda key: database)
    make, _, staff = desk
    a, b = make("admin", 1), make("admin", 2)
    first, other = make("member", 1), make("member", 2)
    with database.scope(account_id="1"):
        await configure(a.dispatch, "claim", 1)
        await a.dispatch.online(0)
        claimed = await a.dispatch.handle(transition(await first.enter(inquiry())), "claim")
        cid = claimed.conversation_id
        await b.dispatch.online(0)
        assert [x.to_response() for x in await a.dispatch.agents()] == [
            {"agentId": "2", "name": "Agent 2", "remaining": 1}
        ]
        full = await b.dispatch.handle(transition(await other.enter(inquiry())), "claim")
        assert await a.dispatch.agents() == []
        for target in [1, 2, 3]:
            with pytest.raises(ServiceException) as denied:
                await a.dispatch.handle(transfer(claimed, target), "transfer")
            assert denied.value.error_code is ErrorCodeConstants.AGENT_UNAVAILABLE
        sent = await a.timeline.send(
            ReplyReqVO(
                conversationId=cid,
                expectedVersion=claimed.version,
                leaseVersion=1,
                requestId=str(uuid4()),
                text="仍可回复",
            )
        )
        await b.dispatch.handle(transition(full), "end")
        staff.remove(2)
        assert await a.dispatch.agents() == []
        with pytest.raises(ServiceException) as revoked:
            await a.dispatch.handle(transfer(claimed, 2), "transfer")
        assert revoked.value.error_code is ErrorCodeConstants.AGENT_UNAVAILABLE
        staff.add(2)
        request = transfer(claimed, 2)
        a.timeline.notifier.register.side_effect = RuntimeError("rollback")
        with pytest.raises(RuntimeError, match="rollback"):
            await a.dispatch.handle(request, "transfer")
        assert (await first.current()).version == claimed.version
        assert (await a.dispatch.configs.get_config()).dispatch_no == 4
        assert await a.dispatch.receptions.count() == 2
        a.timeline.notifier.register.side_effect = None
        result = await a.dispatch.handle(request, "transfer")
        assert await a.dispatch.handle(request, "transfer") == result
        assert await a.timeline.action_result(request.request_id) == result
        assert set(result.to_response()) == {"action", "requestId", "version", "conversationId"}
        with pytest.raises(ServiceException) as changed:
            await a.dispatch.handle(request.model_copy(update={"target_agent_id": 3}), "transfer")
        assert changed.value.error_code is ErrorCodeConstants.REQUEST_ID_CONFLICT
        assert (await b.access.agents.find(2)).last_assigned_no == 5
        history = MessageListReqVO(conversationId=cid)
        with pytest.raises(ServiceException) as hidden:
            await a.timeline.history(history)
        assert hidden.value.error_code is ErrorCodeConstants.CONVERSATION_UNAVAILABLE
        with pytest.raises(ServiceException):
            await a.timeline.send_result(sent.request_id)
        # 全程不投递 WS。末项只有转接线，仍可通过水位和 afterSeq 恢复。
        assert (await first.current()).last_seq == "5"
        for viewer in (first, b):
            page = await viewer.timeline.history(
                MessageListReqVO(conversationId=cid, afterSeq=sent.seq)
            )
            (line,) = page.items
            assert (line.event_type, line.from_name, line.to_name, line.seq) == (
                "transfer",
                "Agent 1",
                "Agent 2",
                "5",
            )
            assert (await viewer.timeline.history(history)).items[-2].text == "仍可回复"
        event = await a.timeline.events.by_key(f"admin:1:{request.request_id}")
        rows = {r.id: r for r in await a.dispatch.receptions.select_list()}
        old, new = rows[event.from_reception_id], rows[event.to_reception_id]
        assert old.ended_at == new.started_at and old.end_reason == "transfer"
        assert new.ended_at is None and old.round_no == new.round_no == 1
        await assert_timeline(first, cid)


@pytest.mark.parametrize("isolation_level", ["READ COMMITTED"])
async def test_history_in_flight_is_bounded_before_transfer(pair, monkeypatch):
    reader = make_desk(pair[0])[0]("admin", 1)
    make, _, _ = make_desk(pair[1])
    a, b = make("admin", 1), make("admin", 2)
    await a.dispatch.online(0)
    await b.dispatch.online(0)
    entered = await make("member", 1).enter(inquiry())
    claimed = await a.dispatch.handle(transition(entered), "claim")
    cid = claimed.conversation_id
    member = reader.access.member

    async def transfer_after_authorization(member_id):
        await member(member_id)
        moved = await a.dispatch.handle(transfer(claimed, 2), "transfer")
        sent = await b.timeline.send(
            ReplyReqVO(
                conversationId=cid,
                expectedVersion=moved.version,
                leaseVersion=1,
                requestId=str(uuid4()),
                text="交接后回复",
            )
        )
        assert sent.seq == "5"

    # 连接一已核实 A 的归属。连接二完成转接并提交回复，再让连接一补拉。
    monkeypatch.setattr(reader.access, "member", transfer_after_authorization)
    page = await asyncio.wait_for(
        reader.timeline.history(MessageListReqVO(conversationId=cid, afterSeq="3")), 10
    )
    assert not any(item.seq == "5" for item in page.items)
    assert (page.version, page.last_seq, page.items) == (2, "3", [])
    recent = await b.timeline.history(MessageListReqVO(conversationId=cid, limit=2))
    assert [item.seq for item in recent.items] == ["4", "5"]
    assert recent.items[0].event_type == "transfer"
    assert recent.items[1].text == "交接后回复"
    older = await b.timeline.history(
        MessageListReqVO(conversationId=cid, beforeSeq=recent.items[0].seq)
    )
    assert [item.seq for item in older.items] == ["1", "2", "3"]


@pytest.mark.parametrize("competing", ["end", "reply", "member"])
async def test_transfer_races_end_or_message(pair, competing):
    make, _, _ = make_desk(pair[0])
    a = make("admin", 2)
    b = make("admin", 1)
    other = make_desk(pair[1])[0]
    await a.dispatch.online(0)
    await b.dispatch.online(0)
    member = make("member", 1)
    claimed = await a.dispatch.handle(transition(await member.enter(inquiry())), "claim")
    cid = claimed.conversation_id
    agent = other("admin", 2)

    async def compete():
        if competing == "end":
            return await agent.dispatch.handle(transition(claimed), "end")
        data = dict(conversationId=cid, expectedVersion=2, text="并发消息", requestId=str(uuid4()))
        if competing == "member":
            return await other("member", 1).timeline.send(ServiceSendReqVO(**data))
        return await agent.timeline.send(ReplyReqVO(**data, leaseVersion=1))

    result, rival = await asyncio.wait_for(
        asyncio.gather(
            a.dispatch.handle(transfer(claimed, 1), "transfer"), compete(), return_exceptions=True
        ),
        10,
    )
    events = await assert_timeline(member, cid)
    current = await member.current()
    assert current.version == 3
    if competing == "end":
        assert sum(isinstance(x, ServiceException) for x in (result, rival)) == 1
        winner = rival if isinstance(result, ServiceException) else result
        assert winner.action == events[-1].event_type
        assert (current.state == "ended") == (winner.action == "end")
    else:
        assert result.action == events[-1].event_type == "transfer"
        if isinstance(rival, ServiceException):
            assert rival.error_code is (
                ErrorCodeConstants.STATE_CONFLICT
                if competing == "member"
                else ErrorCodeConstants.CONVERSATION_UNAVAILABLE
            )
            assert current.last_seq == "4"
        else:
            assert rival.seq == "4" and current.last_seq == "5"
        with pytest.raises(ServiceException):
            await a.timeline.send(
                ReplyReqVO(
                    conversationId=cid,
                    expectedVersion=2,
                    text="迟到",
                    requestId=str(uuid4()),
                    leaseVersion=1,
                )
            )


async def test_auto_heartbeat_resumes_after_rollback_and_revocation(pair):
    make, _, _ = make_desk(pair[0])
    a, b = make("admin", 1).dispatch, make("admin", 2).dispatch
    await a.online(0)
    await b.online(0)
    member = make("member", 1)
    row = await member.enter(inquiry())
    await a.configs.update_by_condition(
        {"assignment_mode": "auto"}, ImConfigDO.id == 10500000020001
    )
    a.timeline.notifier.register.side_effect = RuntimeError("rollback")
    with pytest.raises(RuntimeError, match="rollback"):
        await a.distribute()
    assert (await a.configs.get_config()).dispatch_no == 1
    assert await a.receptions.count() == 0
    assert (await member.current()).last_seq == "2"
    resumed = make_desk(pair[1])[0]("admin", 2).dispatch
    await resumed.heartbeat(1)
    assert (await member.current()).agent_name == "Agent 1"
    async with pair[0].transaction():
        seat = await a.access.agents.find(1, lock=True)
        seat.lease_until -= timedelta(seconds=91)
    await resumed.sweep()
    assert (await member.current()).agent_name == "Agent 2"
    assert [e.event_type for e in await assert_timeline(member, row.conversation_id)] == [
        "enter",
        "auto",
        "requeue",
        "auto",
    ]


async def test_switch_during_dispatch_and_transfer_releases_a_seat(pair, monkeypatch):
    make, _, _ = make_desk(pair[0])
    a, b = make("admin", 1).dispatch, make_desk(pair[1])[0]("admin", 2).dispatch
    first, second = make("member", 1), make("member", 2)
    await a.online(0)
    await b.online(0)
    claimed = await a.handle(transition(await first.enter(inquiry())), "claim")
    await second.enter(inquiry())

    async def mode(value):
        async with pair[1].transaction():
            config = await b.configs.lock()
            config.assignment_mode = value
            config.max_concurrent_per_agent = 1
            config.version += 1

    # 另一调度在取完资格、尚未锁住配置时切回领取。
    await mode("auto")
    original = a._profiles

    async def change_before_lock():
        profiles = await original()
        await mode("claim")
        return profiles

    with monkeypatch.context() as patch:
        patch.setattr(a, "_profiles", change_before_lock)
        await a.distribute()
    assert (await second.current()).state == "waiting"
    assert (await first.current()).agent_name == "Agent 1"
    # 自动模式下有积压，A 转给 B 后立即用 A 的新空位接手队首。
    await mode("auto")
    await a.handle(transfer(claimed, 2), "transfer")
    assert (await first.current()).agent_name == "Agent 2"
    assert (await second.current()).agent_name == "Agent 1"
    assert (await a.access.agents.find(1)).last_assigned_no == 5
    assert (await b.access.agents.find(2)).last_assigned_no == 4
