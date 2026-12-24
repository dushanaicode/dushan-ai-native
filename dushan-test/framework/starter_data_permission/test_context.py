import asyncio
from datetime import UTC, datetime, timedelta
from unittest.mock import AsyncMock

import pytest
from sqlalchemy import bindparam, delete, false, select
from starter_security.test_context_and_adapters import MessageProofs
from starter_security.test_workload import WorkloadProofs

from framework.starter_data_permission.definitions.constants.data_permission_error_codes import (
    DataPermissionErrorCodes,
)
from framework.starter_data_permission.definitions.enums.data_scope import DataScope
from framework.starter_data_permission.exception.data_permission_exception import (
    DataPermissionException,
)
from framework.starter_database.repository.atomic_upsert import AtomicUpsert
from framework.starter_security.exception.security_exception import SecurityException
from framework.starter_security.model.workload_identity import WorkloadIdentity
from framework.starter_security.spi.workload_provider import WorkloadProvider
from server.starter_server import StarterServer

from .test_writes import row


class Exemptions:
    def __init__(self, actions):
        self.actions = actions

    async def workload_actions(self, identity, capability):
        return self.actions[capability]

    async def workload_resources(self, identity, capability):
        return {}

    async def authorize(self, identity, resource, operation, reason):
        if reason != "approved-maintenance":
            return False
        if isinstance(identity, WorkloadIdentity):
            return identity.service_id == "job" and operation == "select"
        return identity.account_id == "m1"


async def test_snapshot_is_fixed_expiry_and_revocation(permission_case):
    case = permission_case
    token, identity = case.issue()
    async with case.enter(token):
        frame = case.service.current()
        assert await case.ids() == [1]
        await case.set_rules(DataScope.ALL)
        assert await case.ids() == [1]
        assert case.service.current() is frame
        case.context.invalidate(identity.family_id)
        with pytest.raises(DataPermissionException):
            await case.ids()
    case.tokens.sessions[identity.token_digest] = identity.model_copy(update={"revoked": True})
    with pytest.raises(SecurityException):
        async with case.enter(token):
            pass
    case.tokens.sessions[identity.token_digest] = identity.model_copy(
        update={"authorization_revision": case.revisions["m1"]}
    )
    case.service.settings = case.service.settings.model_copy(update={"snapshot_seconds": 0.02})
    async with case.enter(token):
        await asyncio.sleep(0.04)
        with pytest.raises(DataPermissionException) as error:
            await case.ids()
        assert error.value.error_code is DataPermissionErrorCodes.STALE


async def test_parallel_subjects_applications_and_stale_tasks(permission_case, config_dir):
    case = permission_case
    await case.set_rules(DataScope.SELF, member="m2")
    await case.set_rules(DataScope.SELF, member="m3")
    credentials = [case.issue()[0], case.issue(member="m2")[0], case.issue(member="m3")[0]]

    async def read(token):
        async with case.enter(token):
            await asyncio.sleep(0)
            return await case.ids()

    assert await asyncio.gather(*(read(token) for token in credentials)) == [[1], [2], [3]]
    other = StarterServer.create_app(
        base_dir=config_dir({"banner": {"enabled": False}}), environ={}
    )
    async with other.router.lifespan_context(other):
        async with case.enter():
            with other.state.application_context.execution():
                with pytest.raises(DataPermissionException):
                    await case.ids()

    release = asyncio.Event()

    async def inherited():
        await release.wait()
        with pytest.raises(DataPermissionException):
            await case.ids()

    async with case.enter():
        child = asyncio.create_task(inherited())
    release.set()
    await child


async def test_exception_cancel_and_close_drain(permission_case):
    case = permission_case
    with pytest.raises(RuntimeError, match="business"):
        async with case.enter():
            raise RuntimeError("business")
    assert case.service._active == 0
    started = asyncio.Event()

    async def work():
        async with case.enter():
            started.set()
            await asyncio.Future()

    task = asyncio.create_task(work())
    await started.wait()
    closing = asyncio.create_task(case.service.close())
    await asyncio.sleep(0)
    assert not closing.done()
    task.cancel()
    with pytest.raises(asyncio.CancelledError):
        await task
    await closing
    assert case.service._active == 0


async def test_cancel_permission_loading_cleans_scope(permission_case):
    case = permission_case
    case.provider.wait = asyncio.Event()
    task = asyncio.create_task(case.security.run(case.issue()[0], case.route, case.ids))
    for _ in range(100):
        if case.provider.calls["rules"]:
            break
        await asyncio.sleep(0.002)
    assert case.provider.calls["rules"] == 1
    task.cancel()
    with pytest.raises(asyncio.CancelledError):
        await task
    assert case.service._active == 0


async def test_exemption_scope_nested_and_identity_map(permission_case):
    case = permission_case
    async with case.enter():
        with pytest.raises(DataPermissionException):
            async with case.service.exempt(case.Item.__table__.key, "select", reason="unapproved"):
                pass
        case.service.exemptions = Exemptions({})
        resource = case.Item.__table__.key
        async with case.service.exempt(resource, "select", reason="approved-maintenance"):
            assert await case.ids() == [1, 2, 3, 4]
            with pytest.raises(RuntimeError):
                async with case.service.exempt(resource, "update", reason="approved-maintenance"):
                    assert case.service.is_exempt(resource, "update")
                    raise RuntimeError()
            assert not case.service.is_exempt(resource, "update")
            assert case.service.is_exempt(resource, "select")
        assert await case.ids() == [1]
        async with case.database.read_session() as session:
            assert (await session.get(case.Item, 1)).id == 1
            async with case.service.exempt(resource, "select", reason="approved-maintenance"):
                with pytest.raises(DataPermissionException):
                    await session.get(case.Item, 1)


async def test_message_reauth_does_not_trust_claims_and_cleans(permission_case):
    case = permission_case
    messages = MessageProofs()
    messages.tokens = case.tokens
    case.security._messages = messages
    token, identity = case.issue()
    payload = b'{"account_id":"m3","all_data":true}'
    async with case.enter(token):
        proof = await case.security.issue_message(payload, audience="dp-test")
    await case.set_rules(DataScope.SELF)

    async def consume(body):
        assert body == payload
        return await case.ids()

    assert await case.security.run_message(
        proof, payload, case.route, consume, audience="dp-test"
    ) == [1]
    assert case.service._active == 0
    with pytest.raises(SecurityException):
        await case.security.run_message(proof, payload, case.route, consume, audience="dp-test")
    with pytest.raises(DataPermissionException):
        case.service.current()


async def test_workload_is_denied_until_explicit_scoped_exemption(permission_case):
    case = permission_case
    messages = WorkloadProofs()
    case.security._messages = messages
    identity = WorkloadIdentity(
        application_id=case.security.settings.application_id,
        domain="admin",
        service_id="job",
        audience="dp-test",
        capabilities=frozenset({"dp:read"}),
        expires_at=datetime.now(UTC) + timedelta(minutes=1),
    )
    case.service.exemptions = Exemptions(
        {"dp:read": {case.Item.__table__.key: frozenset({"select"})}}
    )

    async def consume(payload):
        assert await case.ids() == []
        async with case.service.exempt(
            case.Item.__table__.key, "select", reason="approved-maintenance"
        ):
            assert await case.ids() == [1, 2, 3, 4]
        assert await case.ids() == []

    proof = messages.add(identity, capability="dp:read")
    await case.security.run_workload_message(
        proof, b"body", consume, audience="dp-test", capability="dp:read"
    )
    assert case.service._active == 0


async def test_permission_change_during_loading_rejects_mixed_snapshot(permission_case):
    case = permission_case
    case.provider.wait = asyncio.Event()
    token, _ = case.issue()
    task = asyncio.create_task(case.security.run(token, case.route, case.ids))
    for _ in range(100):
        if case.provider.calls["rules"]:
            break
        await asyncio.sleep(0.002)
    assert case.provider.calls["rules"] == 1
    await case.set_rules(DataScope.ALL)
    case.provider.wait.set()
    with pytest.raises(DataPermissionException) as error:
        await task
    assert error.value.error_code is DataPermissionErrorCodes.STALE
    assert case.service._active == 0


def install_workload(case, actions):
    case.service.exemptions = Exemptions(actions)
    case.security._workloads = AsyncMock(spec=WorkloadProvider)
    case.security._workloads.authenticate.return_value = WorkloadIdentity(
        application_id=case.security.settings.application_id,
        domain="admin",
        service_id="job",
        audience="maintenance",
        capabilities=frozenset(actions),
        expires_at=datetime.now(UTC) + timedelta(minutes=1),
    )


async def test_table_actions_and_custom_row_resource_are_independent(permission_case):
    case = permission_case
    table = case.Child.__table__
    resource = case.registry.require(table).resource
    assert resource != table.key
    read = frozenset({"select"})
    install_workload(case, {"wrong": {resource: read}, "read": {table.key: read}})
    query = select(table.c.id)
    with case.application.execution():
        async with case.security.authorized_workload("maintenance", capability="wrong"):
            async with case.service.exempt(resource, "select", reason="approved-maintenance"):
                with pytest.raises(DataPermissionException) as caught:
                    await case.ids(query)
                assert caught.value.error_code is DataPermissionErrorCodes.DENIED
        async with case.security.authorized_workload("maintenance", capability="read"):
            assert await case.ids(query) == []
            async with case.service.exempt(resource, "select", reason="approved-maintenance"):
                assert await case.ids(query) == [101, 102, 103]


@pytest.mark.parametrize("permission_case", [{"model_scope": "public"}], indirect=True)
async def test_cached_public_object_cannot_cross_workload_or_capability_boundaries(permission_case):
    case = permission_case
    install_workload(case, {"read": {case.Child.__table__.key: frozenset({"select"})}, "empty": {}})
    with case.application.execution():
        async with case.database.read_session() as session:
            child = await session.get(case.Child, 101)
            assert child.id == 101
            async with case.security.authorized_workload("maintenance", capability="empty"):
                with pytest.raises(DataPermissionException) as caught:
                    await session.get(case.Child, 101)
                assert caught.value.error_code is DataPermissionErrorCodes.STALE
                with pytest.raises(DataPermissionException) as denied:
                    await case.ids(select(case.Child.id))
                assert denied.value.error_code is DataPermissionErrorCodes.DENIED
            assert await session.get(case.Child, 101) is child

        async with case.database.read_session() as session:
            async with case.security.authorized_workload("maintenance", capability="read"):
                child = await session.get(case.Child, 101)
                assert child.id == 101
                async with case.security.authorized_workload("maintenance", capability="empty"):
                    with pytest.raises(DataPermissionException) as caught:
                        await session.get(case.Child, 101)
                    assert caught.value.error_code is DataPermissionErrorCodes.STALE
                assert await session.get(case.Child, 101) is child
            with pytest.raises(DataPermissionException) as caught:
                await session.get(case.Child, 101)
            assert caught.value.error_code is DataPermissionErrorCodes.MISSING


@pytest.mark.parametrize("permission_case", [{"model_scope": "public"}], indirect=True)
async def test_public_upsert_requires_both_actions_and_a_matching_target(permission_case):
    case = permission_case
    table = case.Item.__table__
    install_workload(
        case,
        {
            "create": {table.key: frozenset({"insert"})},
            "save": {table.key: frozenset({"insert", "update"})},
        },
    )
    statement = AtomicUpsert(table, ("name",), ("value",)).values(row(1))
    with case.application.execution():
        async with case.security.authorized_workload("maintenance", capability="create"):
            with pytest.raises(DataPermissionException) as caught:
                async with case.database.transaction() as session:
                    await session.execute(statement)
            assert caught.value.error_code is DataPermissionErrorCodes.DENIED
        async with case.security.authorized_workload("maintenance", capability="save"):
            blocked = AtomicUpsert(table, ("name",), ("value",)).values(row(1))
            blocked.access_condition = false()
            with pytest.raises(DataPermissionException) as caught:
                async with case.database.transaction() as session:
                    await session.execute(blocked)
            assert caught.value.error_code is DataPermissionErrorCodes.WRITE
            async with case.database.transaction() as session:
                await session.execute(statement)
        async with case.database.read_session() as session:
            assert await session.scalar(select(table.c.value).where(table.c.id == 1)) == 10


@pytest.mark.parametrize("permission_case", [{"model_scope": "public"}], indirect=True)
async def test_public_parameterized_delete_authorizes_only_locked_cascade_targets(permission_case):
    case = permission_case
    parent, child = case.Item.__table__, case.Child.__table__
    remove = frozenset({"delete"})
    install_workload(
        case,
        {
            "parent": {parent.key: remove},
            "cascade": {parent.key: remove, child.key: remove},
        },
    )
    statement = delete(parent).where(parent.c.id == bindparam("target_id"))
    with case.application.execution():
        async with case.security.authorized_workload("maintenance", capability="parent"):
            with pytest.raises(DataPermissionException) as caught:
                async with case.database.transaction() as session:
                    await session.execute(statement, {"target_id": 1})
            assert caught.value.error_code is DataPermissionErrorCodes.DENIED
        assert await case.ids() == [1, 2, 3, 4]
        assert await case.ids(select(child.c.id)) == [101, 102, 103]
        async with case.security.authorized_workload("maintenance", capability="cascade"):
            async with case.database.transaction() as session:
                await session.execute(statement, {"target_id": 1})
        assert await case.ids() == [2, 3, 4]
        assert await case.ids(select(child.c.id)) == [103]
