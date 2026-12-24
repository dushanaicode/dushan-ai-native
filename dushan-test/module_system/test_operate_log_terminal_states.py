from __future__ import annotations

import asyncio
from contextlib import asynccontextmanager
from dataclasses import replace
from datetime import datetime, timedelta, timezone
from types import SimpleNamespace
from unittest.mock import AsyncMock
from uuid import uuid4

import pytest
from sqlalchemy import select, update

from framework.common.enums import UserTypeEnum
from framework.common.exception import (
    GlobalErrorCodeConstants,
    IllegalArgumentException,
    NotFoundException,
    ServiceException,
)
from framework.common.security.request_identity import RequestIdentity
from framework.starter_security.bizlog.log_record_entry import LogRecordEntry
from framework.starter_security.bizlog.log_record_operation import LogRecordOperation
from framework.starter_security.model.request_audit import RequestAudit
from framework.starter_security.public import (
    LogRecordReservation,
    SecurityRealm,
    SecurityService,
)
from framework.starter_web.public import RoutePolicy
from module_system.dal.dataobject.logger.operate_log_do import OperateLogDO
from module_system.service.logger.operate_log_service import OperateLogService
from module_system.service.logger.operate_log_service_impl import OperateLogServiceImpl


def _operation(
    *,
    event_id: str | None = None,
    trace_id: str | None = "trace-1",
    principal_id: object = "1",
    realm: object = SecurityRealm.ACCOUNT,
    op_type: str = "SYSTEM 用户",
    sub_type: str = "修改用户",
    request: RequestAudit | None = None,
) -> LogRecordOperation:
    identity = (
        RequestIdentity(principal_id=principal_id)
        if isinstance(principal_id, str)
        else RequestIdentity.model_construct(principal_id=principal_id)
    )
    return LogRecordOperation(
        event_id=uuid4().hex if event_id is None else event_id,
        type=op_type,
        sub_type=sub_type,
        occurred_at=datetime.now(timezone.utc),
        identity=identity,
        realm=realm,
        trace_id=trace_id,
        request=request,
    )


def _entry(
    operation: LogRecordOperation,
    *,
    result: str = "success",
    biz_no: object = "42",
    action: object = "更新用户成功",
    extra: str | None = None,
    duration_ms: float = 12.5,
) -> LogRecordEntry:
    return LogRecordEntry(
        operation=operation,
        result=result,
        duration_ms=duration_ms,
        biz_no=biz_no,
        action=action,
        extra=extra,
    )


class _InMemoryOperateLogStore:
    """支持条件更新、行锁读回与并发状态竞争的内存操作日志替身。"""

    def __init__(self) -> None:
        self.rows: dict[int, OperateLogDO] = {}
        self._next_id = 100
        self._lock = asyncio.Lock()

    async def insert(self, row: OperateLogDO) -> OperateLogDO:
        async with self._lock:
            self._next_id += 1
            row.id = self._next_id
            self.rows[row.id] = row
            return row

    async def update_by_condition(self, values: dict[str, object], *conditions) -> int:
        async with self._lock:
            matched = 0
            for row in self.rows.values():
                if self._matches(row, conditions):
                    for key, value in values.items():
                        setattr(row, key, value)
                    matched += 1
            return matched

    async def select_by_id_and_event_id_for_update(
        self, record_id: int, event_id: str
    ) -> OperateLogDO | None:
        async with self._lock:
            row = self.rows.get(record_id)
            if row is None or row.event_id != event_id:
                return None
            return row

    @staticmethod
    def _matches(row: OperateLogDO, conditions) -> bool:
        for expr in conditions:
            column = expr.left.key
            expected = expr.right.value
            actual = getattr(row, column)
            op_name = expr.operator.__name__
            if op_name == "eq":
                if actual != expected:
                    return False
            elif op_name == "gt":
                if actual is None or not (actual > expected):
                    return False
            else:
                raise AssertionError(f"不支持的测试条件操作符：{op_name}")
        return True


def _build_service(store: _InMemoryOperateLogStore) -> OperateLogServiceImpl:
    service = OperateLogServiceImpl()
    service.operate_log_mapper = store
    service.users = SimpleNamespace(
        select_by_id=AsyncMock(
            return_value=SimpleNamespace(username="admin", nickname="管理员", dept_id=10)
        )
    )
    service.ip_settings = SimpleNamespace(enabled=False)
    service.ip_locations = SimpleNamespace(lookup=AsyncMock())
    return service


@pytest.mark.unit
@pytest.mark.parametrize(
    "kwargs",
    [
        {"trace_id": ""},
        {"trace_id": "   "},
        {"event_id": ""},
        {"event_id": "   "},
        {"event_id": " ev-1 "},
        {"op_type": ""},
        {"sub_type": "   "},
        {"principal_id": "not-an-int"},
        {"principal_id": True},
        {"principal_id": "client:42", "realm": SecurityRealm.ACCOUNT},
        {"principal_id": "0", "realm": SecurityRealm.CLIENT},
        {"principal_id": "-1", "realm": SecurityRealm.CLIENT},
        {"principal_id": True, "realm": SecurityRealm.CLIENT},
        {"realm": None},
        {"realm": "system"},
        {"realm": "unknown"},
    ],
)
async def test_reserve_rejects_blank_trace_and_invalid_audit_context(kwargs):
    """审计预留拒绝显式空白追踪编号和缺失必填上下文，仅 None 表示无链路追踪。"""
    store = _InMemoryOperateLogStore()
    service = _build_service(store)
    operation = _operation(**kwargs)

    with pytest.raises(IllegalArgumentException):
        await OperateLogServiceImpl.reserve.__wrapped__(service, operation)
    assert store.rows == {}


@pytest.mark.unit
async def test_reserve_accepts_none_trace_as_untraced_context():
    """无追踪上下文（trace_id=None）允许按空串落库，保留非空追踪原值。"""
    store = _InMemoryOperateLogStore()
    service = _build_service(store)
    untraced = _operation(trace_id=None)
    reservation = await OperateLogServiceImpl.reserve.__wrapped__(service, untraced)
    assert store.rows[int(reservation.handle)].trace_id == ""


@pytest.mark.unit
@pytest.mark.parametrize("principal_id", ["client:42", "42"])
async def test_reserve_projects_client_realm_without_reading_admin_user(principal_id):
    """机器客户端领域按 CLIENT(3) 投影并解析正整数编号，绝不串读同号管理员档案。"""
    store = _InMemoryOperateLogStore()
    service = _build_service(store)
    op = _operation(principal_id=principal_id, realm=SecurityRealm.CLIENT)
    reservation = await OperateLogServiceImpl.reserve.__wrapped__(service, op)

    row = store.rows[int(reservation.handle)]
    assert row.user_id == 42
    assert row.user_type == UserTypeEnum.CLIENT.code
    assert row.user_info == {}
    service.users.select_by_id.assert_not_awaited()


@pytest.mark.unit
async def test_invalid_reservation_handle_event_mismatch_terminal_and_action_fail_fast():
    """非法预留句柄、外围空白/不匹配 event_id、非法终态枚举、非字符串 action 与布尔 biz_no 立即报错。"""
    store = _InMemoryOperateLogStore()
    service = _build_service(store)
    op = _operation(event_id="ev-exact-1")
    res = await OperateLogServiceImpl.reserve.__wrapped__(service, op)

    # 预留句柄含首尾空白时与 event_id 同一严格口径拒绝，不裁剪后命中真实记录
    for padded_handle in (f" {res.handle} ", f"{res.handle} ", f" {res.handle}", f"{res.handle}\n"):
        padded = LogRecordReservation(event_id="ev-exact-1", persistent=True, handle=padded_handle)
        with pytest.raises(IllegalArgumentException):
            await OperateLogServiceImpl.cancel.__wrapped__(service, padded)
        with pytest.raises(IllegalArgumentException):
            await OperateLogServiceImpl.renew.__wrapped__(service, padded)
        with pytest.raises(IllegalArgumentException):
            await OperateLogServiceImpl.finalize.__wrapped__(
                service, padded, _entry(op, result="success", biz_no="1")
            )
        assert store.rows[int(res.handle)].result == "pending"

    # 预留句柄非法（空/非整数/<=0/bool）与 event_id 含首尾空白
    for bad_res in (
        LogRecordReservation(event_id=" ev-exact-1 ", persistent=True, handle=res.handle),
        LogRecordReservation(event_id="ev-exact-1", persistent=True, handle=""),
        LogRecordReservation(event_id="ev-exact-1", persistent=True, handle="0"),
        LogRecordReservation(event_id="ev-exact-1", persistent=True, handle="-5"),
        LogRecordReservation(event_id="ev-exact-1", persistent=True, handle="abc"),
    ):
        with pytest.raises(IllegalArgumentException):
            await OperateLogServiceImpl.cancel.__wrapped__(service, bad_res)
        with pytest.raises(IllegalArgumentException):
            await OperateLogServiceImpl.renew.__wrapped__(service, bad_res)

    # event_id 不匹配
    with pytest.raises(IllegalArgumentException):
        await OperateLogServiceImpl.finalize.__wrapped__(
            service,
            res,
            _entry(_operation(event_id="ev-other"), result="success", biz_no="1"),
        )
    # 无效终态
    for bad_result in ("pending", "unknown", ""):
        with pytest.raises(IllegalArgumentException):
            await OperateLogServiceImpl.finalize.__wrapped__(
                service, res, _entry(op, result=bad_result, biz_no="1")
            )
    # 非字符串 action
    with pytest.raises(IllegalArgumentException):
        await OperateLogServiceImpl.finalize.__wrapped__(
            service, res, _entry(op, result="success", biz_no="1", action=123)
        )
    # 布尔 biz_no
    with pytest.raises(IllegalArgumentException):
        await OperateLogServiceImpl.finalize.__wrapped__(
            service, res, _entry(op, result="success", biz_no=True)
        )
    assert store.rows[int(res.handle)].result == "pending"


@pytest.mark.unit
@pytest.mark.parametrize("bad_biz_no", [None, "", "   ", "abc"])
async def test_finalize_success_rejects_missing_or_invalid_biz_no(bad_biz_no):
    """成功审计终态必须提供有效整数业务编号，禁止伪造 biz_id=0。"""
    store = _InMemoryOperateLogStore()
    service = _build_service(store)
    operation = _operation()
    reservation = await OperateLogServiceImpl.reserve.__wrapped__(service, operation)

    with pytest.raises(IllegalArgumentException):
        await OperateLogServiceImpl.finalize.__wrapped__(
            service, reservation, _entry(operation, result="success", biz_no=bad_biz_no)
        )
    assert store.rows[int(reservation.handle)].result == "pending"


@pytest.mark.unit
@pytest.mark.parametrize("result", ["failure", "cancelled"])
async def test_finalize_non_success_allows_none_biz_no_but_rejects_malformed(result):
    """失败或取消审计允许无业务对象（biz_no=None -> 0），但显式空白或非法编号仍报错。"""
    store = _InMemoryOperateLogStore()
    service = _build_service(store)
    op_ok = _operation()
    res_ok = await OperateLogServiceImpl.reserve.__wrapped__(service, op_ok)
    await OperateLogServiceImpl.finalize.__wrapped__(
        service, res_ok, _entry(op_ok, result=result, biz_no=None, action="执行中断")
    )
    row_ok = store.rows[int(res_ok.handle)]
    assert row_ok.result == result
    assert row_ok.biz_id == 0

    op_bad = _operation()
    res_bad = await OperateLogServiceImpl.reserve.__wrapped__(service, op_bad)
    with pytest.raises(IllegalArgumentException):
        await OperateLogServiceImpl.finalize.__wrapped__(
            service, res_bad, _entry(op_bad, result=result, biz_no="   ", action="执行中断")
        )
    assert store.rows[int(res_bad.handle)].result == "pending"


@pytest.mark.unit
async def test_finalize_cannot_overwrite_cancelled_record():
    """已取消的审计预留遇到迟到完成时返回冲突，绝不覆盖为成功或失败。"""
    store = _InMemoryOperateLogStore()
    service = _build_service(store)
    operation = _operation()
    reservation = await OperateLogServiceImpl.reserve.__wrapped__(service, operation)

    await OperateLogServiceImpl.cancel.__wrapped__(service, reservation)
    assert store.rows[int(reservation.handle)].result == "cancelled"

    with pytest.raises(ServiceException) as exc_info:
        await OperateLogServiceImpl.finalize.__wrapped__(
            service, reservation, _entry(operation, result="success", biz_no="1001", action="完成")
        )
    assert exc_info.value.error_code is GlobalErrorCodeConstants.CONFLICT
    row = store.rows[int(reservation.handle)]
    assert row.result == "cancelled"
    assert row.biz_id == 0
    assert row.action == ""


@pytest.fixture
async def completed_log():
    store = _InMemoryOperateLogStore()
    service = _build_service(store)
    entry = _entry(_operation(), biz_no="500", action="首次完成")
    async with asyncio.timeout(5):
        reservation = await OperateLogServiceImpl.reserve.__wrapped__(service, entry.operation)
        await OperateLogServiceImpl.finalize.__wrapped__(service, reservation, entry)
    return service, reservation, entry, store.rows[int(reservation.handle)]


@pytest.mark.unit
async def test_replay_accepts_same_normalized_content_without_rewriting_duration(completed_log):
    service, reservation, entry, row = completed_log
    replay = replace(entry, biz_no=" 0500 ", extra="", duration_ms=99)
    async with asyncio.timeout(5):
        await OperateLogServiceImpl.finalize.__wrapped__(service, reservation, replay)
    assert (row.result, row.biz_id, row.action, row.extra) == ("success", 500, "首次完成", "")
    assert row.duration_ms == entry.duration_ms


@pytest.mark.unit
@pytest.mark.parametrize("change", [{"biz_no": "999"}, {"action": "重放文案"}, {"extra": "变更"}])
async def test_same_state_conflicts_on_changed_business_content(completed_log, change):
    service, reservation, entry, row = completed_log
    async with asyncio.timeout(5):
        with pytest.raises(ServiceException) as conflict:
            await OperateLogServiceImpl.finalize.__wrapped__(
                service, reservation, replace(entry, **change)
            )
    assert conflict.value.error_code is GlobalErrorCodeConstants.CONFLICT
    assert (row.result, row.biz_id, row.action, row.extra) == ("success", 500, "首次完成", "")


@pytest.mark.unit
async def test_replay_conflicts_on_changed_state_even_with_identical_content(completed_log):
    service, reservation, entry, row = completed_log
    async with asyncio.timeout(5):
        with pytest.raises(ServiceException) as failure_conflict:
            await OperateLogServiceImpl.finalize.__wrapped__(
                service, reservation, replace(entry, result="failure")
            )
        with pytest.raises(ServiceException) as cancel_conflict:
            await OperateLogServiceImpl.cancel.__wrapped__(service, reservation)
    assert failure_conflict.value.error_code is GlobalErrorCodeConstants.CONFLICT
    assert cancel_conflict.value.error_code is GlobalErrorCodeConstants.CONFLICT
    assert row.result == "success"


@pytest.mark.unit
async def test_cancel_replay_is_idempotent():
    store = _InMemoryOperateLogStore()
    service = _build_service(store)
    async with asyncio.timeout(5):
        reservation = await OperateLogServiceImpl.reserve.__wrapped__(service, _operation())
        await OperateLogServiceImpl.cancel.__wrapped__(service, reservation)
        await OperateLogServiceImpl.cancel.__wrapped__(service, reservation)
    assert store.rows[int(reservation.handle)].result == "cancelled"


@pytest.mark.unit
async def test_renew_rejects_expired_finalized_cancelled_and_missing_reservations():
    """续约仅在未过期 pending 态成功；过期、终态和缺失预留均明确报错。"""
    store = _InMemoryOperateLogStore()
    service = _build_service(store)

    # 正常续约
    op_active = _operation()
    res_active = await OperateLogServiceImpl.reserve.__wrapped__(service, op_active)
    before_lease = store.rows[int(res_active.handle)].lease_until
    assert before_lease is not None
    await OperateLogServiceImpl.renew.__wrapped__(service, res_active)
    assert store.rows[int(res_active.handle)].lease_until >= before_lease

    # 租约过期后拒绝续约
    store.rows[int(res_active.handle)].lease_until = datetime.now(timezone.utc).replace(
        tzinfo=None
    ) - timedelta(seconds=1)
    with pytest.raises(ServiceException) as expired_exc:
        await OperateLogServiceImpl.renew.__wrapped__(service, res_active)
    assert expired_exc.value.error_code is GlobalErrorCodeConstants.CONFLICT

    # 终态后拒绝续约
    await OperateLogServiceImpl.cancel.__wrapped__(service, res_active)
    with pytest.raises(ServiceException) as terminal_exc:
        await OperateLogServiceImpl.renew.__wrapped__(service, res_active)
    assert terminal_exc.value.error_code is GlobalErrorCodeConstants.CONFLICT

    # 缺失预留或事件编号不匹配：三写均报 NotFoundException
    missing = LogRecordReservation(event_id="missing-event", persistent=True, handle="999999")
    for call in (
        OperateLogServiceImpl.finalize.__wrapped__(
            service,
            missing,
            _entry(_operation(event_id="missing-event"), result="success", biz_no="1"),
        ),
        OperateLogServiceImpl.cancel.__wrapped__(service, missing),
        OperateLogServiceImpl.renew.__wrapped__(service, missing),
    ):
        with pytest.raises(NotFoundException):
            await call


@pytest.mark.unit
async def test_concurrent_finalize_and_cancel_yield_single_winner():
    """并发完成与取消仅允许一方胜出，落败方得到冲突错误，记录保持胜出终态。"""
    store = _InMemoryOperateLogStore()
    service = _build_service(store)
    operation = _operation()
    reservation = await OperateLogServiceImpl.reserve.__wrapped__(service, operation)

    async with asyncio.timeout(5):
        outcomes = await asyncio.gather(
            OperateLogServiceImpl.finalize.__wrapped__(
                service,
                reservation,
                _entry(operation, result="success", biz_no="777", action="并发完成"),
            ),
            OperateLogServiceImpl.cancel.__wrapped__(service, reservation),
            return_exceptions=True,
        )

    successes = [item for item in outcomes if item is None]
    conflicts = [
        item
        for item in outcomes
        if isinstance(item, ServiceException)
        and item.error_code is GlobalErrorCodeConstants.CONFLICT
    ]
    assert len(successes) == 1
    assert len(conflicts) == 1
    row = store.rows[int(reservation.handle)]
    assert row.result in {"success", "cancelled"}
    assert row.lease_until is None


@asynccontextmanager
async def _authorized_operate_log_service(system_app, admin_client):
    application = system_app.state.application_context
    with application.execution(), system_app.state.database.scope():
        async with application.container.get(SecurityService).authorized(
            admin_client.headers["Authorization"].removeprefix("Bearer "),
            RoutePolicy(realm=SecurityRealm.ACCOUNT),
        ):
            yield application.container.get(OperateLogService), application


@pytest.mark.asyncio(loop_scope="module")
async def test_real_mysql_concurrent_audit_terminal_states(
    admin_client, system_app, system_database
):
    """真 MySQL 下并发终态更新、同态重放、取消冲突、过期续约与缺失预留核验。"""
    async with asyncio.timeout(30):
        async with _authorized_operate_log_service(system_app, admin_client) as (service, app):
            principal_id = app.container.get(SecurityService).context.require().account_id

            # 1. 并发 finalize vs cancel：仅一方胜出，另一方获冲突
            op_race = _operation(
                principal_id=principal_id,
                trace_id="trace-race-" + uuid4().hex[:8],
                request=RequestAudit(
                    "POST", "/admin-api/system/user/create", "127.0.0.1", "pytest"
                ),
            )
            res_race = await service.reserve(op_race)
            await service.renew(res_race)

            async def _run_in_scope(coro_factory):
                with app.execution(), system_app.state.database.scope():
                    async with app.container.get(SecurityService).authorized(
                        admin_client.headers["Authorization"].removeprefix("Bearer "),
                        RoutePolicy(realm=SecurityRealm.ACCOUNT),
                    ):
                        return await coro_factory(app.container.get(OperateLogService))

            outcomes = await asyncio.gather(
                _run_in_scope(
                    lambda svc: svc.finalize(
                        res_race,
                        _entry(op_race, result="success", biz_no="8888", action="真库并发完成"),
                    )
                ),
                _run_in_scope(lambda svc: svc.cancel(res_race)),
                return_exceptions=True,
            )
            assert sum(item is None for item in outcomes) == 1, outcomes
            assert (
                sum(
                    isinstance(item, ServiceException)
                    and item.error_code is GlobalErrorCodeConstants.CONFLICT
                    for item in outcomes
                )
                == 1
            ), outcomes

            async with system_app.state.database.read_session(force_primary=True) as session:
                winner_row = (
                    await session.execute(
                        select(OperateLogDO).where(OperateLogDO.id == int(res_race.handle))
                    )
                ).scalar_one()
            assert winner_row.result in {"success", "cancelled"}
            assert winner_row.lease_until is None

            # 同态重放胜出者幂等，重放落败者冲突
            if winner_row.result == "success":
                await service.finalize(
                    res_race,
                    _entry(op_race, biz_no="8888", action="真库并发完成", duration_ms=99),
                )
                with pytest.raises(ServiceException) as conflict:
                    await service.finalize(
                        res_race, _entry(op_race, biz_no="9999", action="不应覆盖")
                    )
                assert conflict.value.error_code is GlobalErrorCodeConstants.CONFLICT
                with pytest.raises(ServiceException) as exc:
                    await service.cancel(res_race)
                assert exc.value.error_code is GlobalErrorCodeConstants.CONFLICT
            else:
                await service.cancel(res_race)
                with pytest.raises(ServiceException) as exc:
                    await service.finalize(
                        res_race,
                        _entry(op_race, result="success", biz_no="8888", action="不应覆盖"),
                    )
                assert exc.value.error_code is GlobalErrorCodeConstants.CONFLICT

            # 2. 取消后迟到完成冲突且不覆写
            op_cancelled = _operation(principal_id=principal_id, trace_id=None)
            res_cancelled = await service.reserve(op_cancelled)
            await service.cancel(res_cancelled)
            with pytest.raises(ServiceException) as cancel_exc:
                await service.finalize(
                    res_cancelled,
                    _entry(op_cancelled, result="success", biz_no="7001", action="迟到完成"),
                )
            assert cancel_exc.value.error_code is GlobalErrorCodeConstants.CONFLICT
            async with system_app.state.database.read_session(force_primary=True) as session:
                cancelled_row = (
                    await session.execute(
                        select(OperateLogDO).where(OperateLogDO.id == int(res_cancelled.handle))
                    )
                ).scalar_one()
            assert cancelled_row.result == "cancelled"
            assert cancelled_row.biz_id == 0

            # 3. 租约过期后续约报错
            op_expired = _operation(principal_id=principal_id, trace_id="trace-exp")
            res_expired = await service.reserve(op_expired)
            async with system_app.state.database.transaction(propagation="requires_new") as session:
                await session.execute(
                    update(OperateLogDO)
                    .where(OperateLogDO.id == int(res_expired.handle))
                    .values(
                        lease_until=datetime.now(timezone.utc).replace(tzinfo=None)
                        - timedelta(minutes=1)
                    )
                )
            with pytest.raises(ServiceException) as expired_exc:
                await service.renew(res_expired)
            assert expired_exc.value.error_code is GlobalErrorCodeConstants.CONFLICT

            # 4. 缺失预留报错 NotFoundException
            missing = LogRecordReservation(
                event_id="missing-" + uuid4().hex[:8], persistent=True, handle="9223372036854775800"
            )
            with pytest.raises(NotFoundException):
                await service.cancel(missing)
