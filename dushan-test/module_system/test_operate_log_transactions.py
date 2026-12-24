import asyncio
from types import SimpleNamespace
from unittest.mock import AsyncMock

import pytest

from fixtures.config_factory import ConfigFactory
from framework.common.exception import ServiceException
from framework.starter_database.exception.transaction_outcome import TransactionOutcome
from framework.starter_database.public import (
    AfterCommitException,
    DatabaseException,
    DatabaseSettings,
    SessionProvider,
)
from framework.starter_database.session.managed_async_session import ManagedAsyncSession
from framework.starter_di.public import ApplicationContext
from framework.starter_security.bizlog.expression.expression_options import ExpressionOptions
from framework.starter_security.bizlog.expression.expression_utils import ExpressionUtils
from framework.starter_security.public import (
    BizLogService,
    LogRecordContext,
    LogRecordProvider,
    LogRecordReservation,
    LogRecordSpec,
    SecurityException,
    SecurityRealm,
    SecuritySettings,
)
from module_system.service.permission.permission_cache_service_impl import (
    PermissionCacheServiceImpl,
)
from module_system.service.permission.role_service_impl import RoleServiceImpl
from module_system.service.user.admin_user_service_impl import AdminUserServiceImpl

pytestmark = pytest.mark.unit


@pytest.fixture
async def audit(monkeypatch):
    """实际事务、装饰器和审计渲染，预留与终态只记录在内存。"""
    values = ConfigFactory.values()
    db = values["config"]["models"]["database"]
    db.update(
        enabled=True,
        health_check_enabled=False,
        slow_query_enabled=False,
        sources=[
            dict(
                name="primary",
                role="primary",
                url="sqlite+aiosqlite:///:memory:",
                weight=100,
                pool=None,
                tls=None,
            )
        ],
    )
    database = SessionProvider(DatabaseSettings.model_validate(db))
    settings = SimpleNamespace(
        bizlog_enabled=True,
        provider_timeout_seconds=2,
        bizlog_max_length=256,
        bizlog_renew_seconds=30,
    )
    provider = AsyncMock(spec=LogRecordProvider)
    provider.reserve.side_effect = lambda op: LogRecordReservation(op.event_id, True, op.event_id)
    renewals = []

    def create_task(callback, reservation, *, name, continuation):
        task = asyncio.create_task(callback(reservation), name=name)
        renewals.append(task)
        return task

    application = SimpleNamespace(tasks=SimpleNamespace(create_task=create_task))
    binding = SimpleNamespace(application=application)
    security = SimpleNamespace(
        application=application,
        require=lambda: SimpleNamespace(account_id="1", realm=SecurityRealm.ACCOUNT),
        request_audit=lambda: None,
    )
    values["expression"]["enabled"] = True
    service = BizLogService(
        settings,
        provider,
        security,
        LogRecordContext(binding.application),
        ExpressionUtils(ExpressionOptions.model_validate(values["expression"])),
    )
    beans = {SecuritySettings: settings, SessionProvider: database, BizLogService: service}
    monkeypatch.setattr(ApplicationContext, "current_execution", lambda: binding)
    monkeypatch.setattr(ApplicationContext, "lookup", beans.__getitem__)
    async with asyncio.timeout(10), database.lifespan():
        yield service
        await service.close()
        assert all(task.cancelled() for task in renewals)


@pytest.fixture
def users(audit):
    users = AdminUserServiceImpl()
    users.security_settings = audit.settings
    users.log_context = audit.context
    users.access_policy = SimpleNamespace(is_owner=lambda user_id: user_id == 9)
    users.revisions = SimpleNamespace(advance=AsyncMock())
    users.user_mapper = SimpleNamespace(
        select_by_id=AsyncMock(
            side_effect=lambda user_id: SimpleNamespace(id=user_id, nickname=f"用户{user_id}")
        ),
        delete_by_id=AsyncMock(),
    )
    users.user_post_mapper = SimpleNamespace(delete_by_user_id=AsyncMock())
    users.permission_service = SimpleNamespace(process_user_deleted=AsyncMock())
    users.permission_cache = PermissionCacheServiceImpl()
    users.permission_cache.database = ApplicationContext.lookup(SessionProvider)
    users.permission_cache.cache = SimpleNamespace(delete_all=AsyncMock())
    return users


async def test_rejected_second_user_rolls_back_every_audit_entry(audit, users):
    async with asyncio.timeout(5):
        with pytest.raises(SecurityException):
            await users.delete_user_batch([7, 9])
    users.user_mapper.delete_by_id.assert_awaited_once_with(7)
    users.permission_cache.cache.delete_all.assert_not_awaited()
    assert audit.provider.reserve.await_count == 2
    entries = [call.args[1] for call in audit.provider.finalize.await_args_list]
    assert [entry.result for entry in entries] == ["failure", "failure"]
    assert {entry.biz_no for entry in entries} == {"7", None}


async def test_missing_second_role_rolls_back_every_audit_entry(audit):
    roles = RoleServiceImpl()
    roles.security_settings = audit.settings
    roles.log_context = audit.context
    roles.settings = SimpleNamespace(allow_modify_system_role=True)
    roles.revisions = SimpleNamespace(advance=AsyncMock())
    roles.role_mapper = SimpleNamespace(
        select_by_id=AsyncMock(side_effect=[SimpleNamespace(id=7, name="角色", code="test"), None]),
        delete_by_id=AsyncMock(),
    )
    roles.permission_service = SimpleNamespace(process_role_deleted=AsyncMock())
    async with asyncio.timeout(5):
        with pytest.raises(ServiceException):
            await roles.delete_role_batch([7, 8])
    roles.role_mapper.delete_by_id.assert_awaited_once_with(7)
    assert audit.provider.reserve.await_count == 2
    entries = [call.args[1] for call in audit.provider.finalize.await_args_list]
    assert [entry.result for entry in entries] == ["failure", "failure"]


@pytest.mark.parametrize("batch", [False, True])
async def test_required_cache_failure_preserves_committed_business_success(audit, users, batch):
    users.permission_cache.cache.delete_all.side_effect = RuntimeError("private-detail")
    async with asyncio.timeout(5):
        with pytest.raises(AfterCommitException) as raised:
            if batch:
                await users.delete_user_batch([7, 8])
            else:
                await users.delete_user(7)
    assert raised.value.outcome is TransactionOutcome.COMMITTED
    entries = [call.args[1] for call in audit.provider.finalize.await_args_list]
    assert len(entries) == (2 if batch else 1)
    for entry in entries:
        assert entry.result == "success"
        assert "附属操作失败" in entry.action
        assert f"用户{entry.biz_no}" in entry.action
        assert "private-detail" not in entry.action


@pytest.mark.parametrize("batch", [False, True])
async def test_lost_commit_response_leaves_reservations_pending(audit, users, monkeypatch, batch):
    commit = ManagedAsyncSession.commit

    async def lose_response(session):
        await commit(session)
        raise ConnectionError("private-detail")

    monkeypatch.setattr(ManagedAsyncSession, "commit", lose_response)
    async with asyncio.timeout(5):
        with pytest.raises(DatabaseException) as raised:
            if batch:
                await users.delete_user_batch([7, 8])
            else:
                await users.delete_user(7)
    assert raised.value.outcome is TransactionOutcome.UNKNOWN
    assert audit.provider.reserve.await_count == (2 if batch else 1)
    audit.provider.finalize.assert_not_awaited()
    audit.provider.cancel.assert_not_awaited()
    assert audit.written == 0


async def test_batch_finalizes_each_user_only_after_commit_callbacks(audit, users):
    observed = []
    users.permission_cache.cache.delete_all.side_effect = lambda key: observed.append(
        audit.provider.finalize.await_count
    )
    async with asyncio.timeout(5):
        assert await users.delete_user_batch([7, 8]) == 2
    assert observed and set(observed) == {0}
    entries = [call.args[1] for call in audit.provider.finalize.await_args_list]
    assert [(entry.biz_no, entry.result) for entry in entries] == [
        ("7", "success"),
        ("8", "success"),
    ]
    assert [entry.action for entry in entries] == ["删除了用户【用户7】", "删除了用户【用户8】"]


@pytest.mark.parametrize("failure", ["group", "independent_cause", "rollback"])
async def test_outer_rollback_cannot_settle_an_independent_unknown(
    audit, users, monkeypatch, failure
):
    unknown = DatabaseException().set_outcome(TransactionOutcome.UNKNOWN)
    if failure == "group":
        error = ExceptionGroup("业务异常组", [unknown])
    elif failure == "independent_cause":
        error = DatabaseException(cause=unknown)
    else:
        error = ValueError("业务异常")
        monkeypatch.setattr(
            ManagedAsyncSession, "rollback", AsyncMock(side_effect=DatabaseException())
        )

    users.user_mapper.delete_by_id.side_effect = [None, error]
    async with asyncio.timeout(5):
        with pytest.raises(type(error)) as raised:
            await users.delete_user_batch([7, 8])
    assert raised.value is error
    if failure == "independent_cause":
        assert error.outcome is TransactionOutcome.ROLLED_BACK
        assert error.retryable is False
        assert unknown.outcome is TransactionOutcome.UNKNOWN
        evidence = error.__cause__
        assert isinstance(evidence, DatabaseException)
        assert evidence is not unknown
        assert evidence.outcome is TransactionOutcome.UNKNOWN
        assert evidence.__cause__ is evidence.__context__ is evidence.__traceback__ is None
    if failure == "rollback":
        assert isinstance(error.__cause__, ExceptionGroup)
    assert audit.provider.reserve.await_count == 2
    audit.provider.finalize.assert_not_awaited()
    audit.provider.cancel.assert_not_awaited()
    assert audit.written == 0


@pytest.mark.parametrize("failure", ["missing", "context", "conflicting", "bad_commit", "mixed"])
async def test_audit_holds_incomplete_or_contradictory_database_results(audit, failure):
    error = DatabaseException()
    if failure == "context":
        error = RuntimeError("外层")
        error.__context__ = DatabaseException().set_outcome(TransactionOutcome.UNKNOWN)
    elif failure == "conflicting":
        error = ExceptionGroup(
            "相互矛盾",
            [
                AfterCommitException(),
                DatabaseException().set_outcome(TransactionOutcome.ROLLED_BACK),
            ],
        )
    elif failure == "bad_commit":
        error.set_outcome(TransactionOutcome.COMMITTED)
        error.retryable = True
    elif failure == "mixed":
        error = AfterCommitException(
            cause=DatabaseException().set_outcome(TransactionOutcome.UNKNOWN)
        )

    async with asyncio.timeout(5):
        with pytest.raises(type(error)) as raised:
            await audit.invoke(
                LogRecordSpec("用户", "删除", "完成", "7"), AsyncMock(side_effect=error), {}
            )
    assert raised.value is error
    audit.provider.reserve.assert_awaited_once()
    audit.provider.finalize.assert_not_awaited()
    audit.provider.cancel.assert_not_awaited()


async def test_wrapped_commit_keeps_success_with_secondary_failure(audit):
    error = RuntimeError("外层")
    error.__cause__ = AfterCommitException()
    async with asyncio.timeout(5):
        with pytest.raises(RuntimeError) as raised:
            await audit.invoke(
                LogRecordSpec("用户", "删除", "完成", "7"), AsyncMock(side_effect=error), {}
            )
    assert raised.value is error
    entry = audit.provider.finalize.await_args.args[1]
    assert entry.result == "success"
    assert "附属操作失败" in entry.action


@pytest.mark.parametrize("unknown", [False, True])
async def test_after_commit_database_error_keeps_independent_outcome(audit, users, unknown):
    error = DatabaseException()
    if unknown:
        error.set_outcome(TransactionOutcome.UNKNOWN)
    users.permission_cache.cache.delete_all.side_effect = error
    async with asyncio.timeout(5):
        with pytest.raises(AfterCommitException) as raised:
            await users.delete_user(7)
    assert raised.value.outcome is TransactionOutcome.COMMITTED
    assert error.context["phase"] == "after_commit"
    audit.provider.reserve.assert_awaited_once()
    audit.provider.cancel.assert_not_awaited()
    if unknown:
        audit.provider.finalize.assert_not_awaited()
    else:
        audit.provider.finalize.assert_awaited_once()
        assert audit.provider.finalize.await_args.args[1].result == "success"


@pytest.mark.parametrize("rollback", [False, True])
async def test_database_close_failure_does_not_reverse_known_outcome(
    audit, users, monkeypatch, rollback
):
    close = ManagedAsyncSession.close

    async def fail_close(session):
        await close(session)
        raise DatabaseException()

    monkeypatch.setattr(ManagedAsyncSession, "close", fail_close)
    if rollback:
        users.user_mapper.delete_by_id.side_effect = DatabaseException()
    async with asyncio.timeout(5):
        with pytest.raises(DatabaseException) as raised:
            await users.delete_user(7)
    assert raised.value.outcome is (
        TransactionOutcome.ROLLED_BACK if rollback else TransactionOutcome.COMMITTED
    )
    audit.provider.finalize.assert_awaited_once()
    assert audit.provider.finalize.await_args.args[1].result == (
        "failure" if rollback else "success"
    )
    audit.provider.cancel.assert_not_awaited()
