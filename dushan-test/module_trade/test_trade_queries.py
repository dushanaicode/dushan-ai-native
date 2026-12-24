import json
from datetime import UTC, datetime, timedelta
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import AsyncMock, Mock

import pytest
from fastapi import FastAPI
from httpx import ASGITransport, AsyncClient
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession, create_async_engine

from fixtures.config_factory import ConfigFactory
from fixtures.database_fixtures import owned_tables
from framework.common.exception import GlobalErrorCodeConstants, ServiceException
from framework.common.page import PageSettings
from framework.starter_database.pagination.sql_paginator import SqlPaginator
from framework.starter_database.public import DatabaseSettings, SessionProvider
from framework.starter_security.public import SecurityException, SecurityRealm
from module_infra.api.config.config_api import ConfigApi
from module_pay.api.refund.dto.pay_refund_resp_dto import PayRefundRespDTO
from module_pay.definitions.enums.order_state_enum import OrderState as PayState
from module_trade.controller.vo.trade_req_vo import (
    AdminOrderPageReqVO,
    MemberOrderPageReqVO,
    RefundPageReqVO,
)
from module_trade.convert import trade_convert as view
from module_trade.dal.dataobject.trade_order_do import TradeOrderDO
from module_trade.dal.dataobject.trade_order_log_do import TradeOrderLogDO
from module_trade.dal.dataobject.trade_refund_do import TradeRefundDO
from module_trade.dal.mapper.trade_order_log_mapper import TradeOrderLogMapper
from module_trade.dal.mapper.trade_order_mapper import TradeOrderMapper
from module_trade.dal.mapper.trade_refund_mapper import TradeRefundMapper
from module_trade.definitions.constants.error_code_constants import ErrorCodeConstants as Errors
from module_trade.definitions.constants.trade_permission_constants import TradePermissions as Perm
from module_trade.router import routers
from module_trade.service.bo.trade_state_bo import Operator, Payment, TradeState
from module_trade.service.trade_query_service_impl import TradeQueryServiceImpl

pytestmark = pytest.mark.unit
NOW = datetime(2026, 12, 22, 10)
PAY = Payment(PayState.PAID, 3, False, True, NOW, None)
CONTRACTS = Path(__file__).parent / "contracts"
FILTERS = dict(page=1, pageSize=10, createTime=[NOW.isoformat(), NOW.isoformat()])


def order(identifier, member, **fields):
    return TradeOrderDO(
        **(
            dict(
                id=identifier,
                member_id=member,
                pay_order_id=100 + identifier,
                order_no=f"{identifier:032X}",
                spu_id=9,
                sku_id=10,
                spu_version=3,
                product_name="杯",
                spec_key="0",
                spec_text=None,
                fulfillment_type="EXPRESS",
                unit_price_fen=700,
                amount_fen=1400,
                quantity=2,
                currency="CNY",
                state="TO_FULFILL",
                version=2,
                expires_at=NOW,
                paid_at=NOW,
                create_time=NOW,
                update_time=NOW,
                receiver_name="渡山一号",
                receiver_mobile="电话",
                receiver_address="地址",
            )
            | fields
        )
    )


def refund(identifier, state):
    return TradeRefundDO(
        id=identifier,
        order_id=1,
        biz_refund_no=f"{identifier:032X}",
        state=state,
        version=1,
        amount_fen=1400,
        request_reason="申请",
        create_time=NOW,
        update_time=NOW,
        review_note="驳回原因" if state == "REJECTED" else None,
        reviewed_at=NOW if state == "REJECTED" else None,
        reviewer_id=5 if state == "REJECTED" else None,
    )


@pytest.fixture
async def engine(tmp_path):
    url = f"sqlite+aiosqlite:///{(tmp_path / 'trade.db').as_posix()}"
    models = (TradeOrderDO, TradeRefundDO, TradeOrderLogDO)
    engine = create_async_engine(url)
    async with owned_tables(engine, tables=[model.__table__ for model in models]):
        yield engine


async def test_order_constraints_require_due_cursor_and_delivery_facts(engine):
    claimed = dict(claimed_by=5, claimed_at=NOW)
    pending = dict(state="WAIT_PAY", paid_at=None, next_check_at=NOW)
    shipped = dict(
        **claimed,
        state="SHIPPED",
        carrier="快递",
        tracking_no="T01",
        shipped_at=NOW,
        auto_receive_at=NOW,
        next_check_at=NOW,
    )
    completed = dict(
        **claimed,
        state="COMPLETED",
        fulfillment_type="MANUAL",
        receiver_name=None,
        receiver_mobile=None,
        receiver_address=None,
        delivery_target="开通对象",
        quantity=1,
        amount_fen=700,
        delivery_ref="M01",
        delivery_note="已开通",
        completed_at=NOW,
    )
    for fields, constraint in [
        (pending | {"next_check_at": None}, "ck_tr_o_due"),
        (shipped | {"next_check_at": None}, "ck_tr_o_due"),
        (claimed | {"state": "REFUNDED"}, "ck_tr_o_claim"),
        (shipped | {"carrier": "  "}, "ck_tr_o_ship"),
        (shipped | {"tracking_no": "  "}, "ck_tr_o_ship"),
        (completed | {"delivery_ref": "  "}, "ck_tr_o_manual"),
        (completed | {"delivery_note": "  "}, "ck_tr_o_manual"),
    ]:
        with pytest.raises(IntegrityError, match=constraint):
            async with AsyncSession(engine) as session, session.begin():
                session.add(order(1, 11, **fields))

    async with AsyncSession(engine) as session, session.begin():
        for identifier, fields in enumerate(
            [
                pending,
                shipped,
                completed,
                {"state": "REFUNDED"},
                shipped | {"state": "REFUNDED", "next_check_at": None},
                completed | {"state": "REFUNDED"},
            ],
            start=1,
        ):
            session.add(order(identifier, 11, **fields))


@pytest.fixture
async def query(engine):
    url = str(engine.url)
    settings = ConfigFactory.values()["config"]["models"]["database"]
    settings.update(
        enabled=True,
        health_check_enabled=False,
        id_strategy="snowflake",
        snowflake_machine_id=793,
        sources=[dict(name="primary", role="primary", weight=100, pool=None, tls=None, url=url)],
    )
    async with SessionProvider(DatabaseSettings.model_validate(settings)).lifespan() as db:
        service = TradeQueryServiceImpl()
        service.orders = TradeOrderMapper()
        service.refunds = TradeRefundMapper()
        service.logs = TradeOrderLogMapper()
        for mapper in (service.orders, service.refunds, service.logs):
            mapper.session_provider = db
            mapper.paginator = SqlPaginator(ConfigFactory.build(PageSettings, "page"))
        service.members = AsyncMock()
        service.members.get_user_map.return_value = {
            11: SimpleNamespace(nickname="渡山"),
            22: SimpleNamespace(nickname=None),
        }
        service.admins = AsyncMock()
        service.admins.get_user_map.return_value = {5: SimpleNamespace(nickname="渡山助理")}
        service.security = Mock()
        service.auth = AsyncMock()
        service.auth.has_permissions.return_value = True
        service.security.require.return_value = SimpleNamespace(
            realm=SecurityRealm.ACCOUNT, domain="member", account_id="11"
        )
        with db.scope(account_id="11"):
            # 测试数据固定在时间闭区间的两端，避免受管写入用当前审计时间替换。
            async with AsyncSession(engine) as session, session.begin():
                session.add_all([order(1, 11, version=5), order(2, 22), order(3, 11)])
                await session.flush()
                session.add_all([refund(31, "REJECTED"), refund(32, "REQUESTED")])
                for version, action, source, target, actor, identifier, ref in [
                    (5, "APPLY", "TO_FULFILL", "TO_FULFILL", "MEMBER", 11, 32),
                    (4, "REJECT", "TO_FULFILL", "TO_FULFILL", "ADMIN", 5, 31),
                    (3, "APPLY", "TO_FULFILL", "TO_FULFILL", "MEMBER", 11, 31),
                    (2, "PAID", "WAIT_PAY", "TO_FULFILL", "PAY_NOTICE", None, None),
                    (1, "CREATE", None, "WAIT_PAY", "MEMBER", 11, None),
                ]:
                    session.add(
                        TradeOrderLogDO(
                            id=100 - version,
                            order_id=1,
                            order_version=version,
                            action=action,
                            from_state=source,
                            to_state=target,
                            actor_type=actor,
                            actor_id=identifier,
                            event_no="N2" if action == "PAID" else None,
                            refund_id=ref,
                            occurred_at=NOW,
                            create_time=NOW,
                            update_time=NOW,
                        )
                    )
            yield service


async def test_member_scope_precedes_payment_and_omits_staff_fields(query):
    for identifier in (2, 99):
        with pytest.raises(ServiceException) as error:
            await query.member_order(identifier)
        assert error.value.error_code == Errors.NOT_FOUND
    query._payment = AsyncMock(return_value=PAY)
    page = await query.member_page(MemberOrderPageReqVO(page=1, pageSize=10))
    assert page.total == 2 and [r.id for r in page.items] == ["3", "1"]
    assert [r.refund_state for r in page.items] == [None, "REQUESTED"]
    assert not (
        {"receiver", "deliveryTarget", "memberId", "claimedBy"} & page.items[0].to_response().keys()
    )
    detail = await query.member_order(1)
    assert detail.receiver.full_address == "地址" and not detail.can_apply_refund
    assert [(r.id, r.review_note) for r in detail.refunds] == [("32", None), ("31", "驳回原因")]
    assert not ({"claimedBy", "deliveryRef", "timeline"} & detail.to_response().keys())
    assert "evidenceRef" not in detail.refunds[0].to_response()
    for row in (page.items[0], detail, *detail.refunds):
        assert not {"memberNickname", "claimedByName", "actorName"} & row.to_response().keys()
    query.members.get_user_map.assert_not_awaited()
    query.admins.get_user_map.assert_not_awaited()
    with pytest.raises(SecurityException):
        await query.order(1)
    query.security.require.return_value.domain = "admin"
    with pytest.raises(SecurityException):
        await query.member_order(1)
    query.security.require.return_value.realm = SecurityRealm.CLIENT
    with pytest.raises(SecurityException):
        await query.order(1)


async def test_admin_names_batched_by_role_and_missing_names(query, engine):
    query.security.require.return_value.domain = "admin"
    query._payment = AsyncMock(return_value=PAY)
    async with AsyncSession(engine) as session, session.begin():
        for identifier, claimant in [(4, 5), (5, 11)]:
            session.add(
                order(identifier, 11, state="FULFILLING", claimed_by=claimant, claimed_at=NOW)
            )
    page = await query.order_page(AdminOrderPageReqVO(**FILTERS))
    rows = {int(row.id): row for row in page.items}
    assert rows[1].member_nickname == "渡山" and rows[2].member_nickname is None
    assert rows[1].claimed_by is rows[1].claimed_by_name is None
    assert rows[4].claimed_by_name == "渡山助理"
    assert rows[5].claimed_by == "11" and rows[5].claimed_by_name is None
    query.members.get_user_map.assert_awaited_once_with({11, 22})
    query.admins.get_user_map.assert_awaited_once_with({5, 11})
    query.members.reset_mock()
    query.admins.reset_mock()
    detail = await query.order(1)
    assert [event.actor_name for event in detail.timeline] == [
        "渡山",
        None,
        "渡山",
        "渡山助理",
        "渡山",
    ]
    query.members.get_user_map.assert_awaited_once_with({11})
    query.admins.get_user_map.assert_awaited_once_with({5})
    query.members.reset_mock()
    refunds = await query.refund_page(RefundPageReqVO(**FILTERS))
    assert [row.member_nickname for row in refunds.items] == ["渡山", "渡山"]
    query.members.get_user_map.assert_awaited_once_with({11})
    query.members.get_user_map.return_value = {}
    assert (await query.refund(32)).member_nickname is None


async def test_admin_page_time_range_timeline_and_dual_permission(query):
    query.security.require.return_value.domain = "admin"
    query._payment = AsyncMock(return_value=PAY)
    query.auth.has_permissions.return_value = False
    with pytest.raises(SecurityException):
        await query.refund(32)
    query.auth.has_permissions.assert_awaited_once_with(*Perm.REFUND_READ)
    query._payment.assert_not_awaited()
    query.auth.has_permissions.side_effect = lambda *grants: set(grants) <= set(Perm.REVIEW)
    req = AdminOrderPageReqVO(
        **FILTERS,
        memberId="11",
        payOrderId="101",
        fulfillmentType="EXPRESS",
        orderNo=f"{1:032X}",
        state="TO_FULFILL",
    )
    page = await query.order_page(req)
    assert page.total == 1 and page.items[0].member_id == "11"
    detail = await query.order(1)
    assert detail.receiver is None and not detail.can_claim
    assert [log.order_version for log in detail.timeline] == [1, 2, 3, 4, 5]
    refunds = await query.refund_page(RefundPageReqVO(**FILTERS, orderNo=f"{1:032X}"))
    assert [r.id for r in refunds.items] == ["32", "31"] and refunds.total == 2
    filtered = await query.refund_page(
        RefundPageReqVO(**FILTERS, state="REJECTED", bizRefundNo=f"{31:032X}")
    )
    assert filtered.total == 1 and filtered.items[0].id == "31"
    pending = await query.refund(32)
    assert pending.can_reject and not pending.can_approve
    query.auth.has_permissions.side_effect = None
    query.auth.has_permissions.return_value = True
    assert (await query.refund(32)).can_approve
    empty = await query.refund_page(RefundPageReqVO(**FILTERS, orderNo=f"{2:032X}"))
    assert empty.items == [] and empty.total == 0


@pytest.mark.parametrize("mode", ["EXPRESS", "MANUAL"])
@pytest.mark.parametrize("domain", ["admin", "member"])
async def test_detail_rejects_handover_between_primary_reads(query, engine, domain, mode):
    user = query.security.require.return_value
    user.domain = domain
    if domain == "admin":
        user.account_id = "5"
    detail = query.order if domain == "admin" else query.member_order

    async def commit(version, actor_id, claimant):
        async with AsyncSession(engine) as session, session.begin():
            row = await session.get(TradeOrderDO, 3)
            assert row.version == version - 1
            if version == 3 and mode == "MANUAL":
                row.fulfillment_type = mode
                row.quantity = 1
                row.unit_price_fen = row.amount_fen
                row.receiver_name = row.receiver_mobile = row.receiver_address = None
                row.delivery_target = "开通对象"
            source = row.state
            row.version = version
            row.claimed_by = claimant
            row.claimed_at = NOW if claimant is not None else None
            row.state = "FULFILLING" if claimant is not None else "TO_FULFILL"
            session.add(
                TradeOrderLogDO(
                    id=200 + version,
                    order_id=row.id,
                    order_version=version,
                    action="CLAIM" if claimant is not None else "RELEASE",
                    from_state=source,
                    to_state=row.state,
                    actor_type="ADMIN",
                    actor_id=actor_id,
                    reason="已停止办理，未交付" if claimant is None else None,
                    occurred_at=NOW,
                    create_time=NOW,
                    update_time=NOW,
                )
            )

    await commit(3, 5, 5)

    async def during_payment(first):
        # 在等待支付快照的同一暂停点，另外两个写事务依次提交解除、重新领取。
        assert (first.version, first.claimed_by) == (3, 5)
        await commit(4, 5, None)
        await commit(5, 6, 6)
        return PAY

    query._payment = during_payment
    with pytest.raises(ServiceException) as error:
        await detail(3)
    assert error.value.error_code == Errors.VERSION_CONFLICT

    query._payment = AsyncMock(return_value=PAY)
    fresh = await detail(3)
    assert fresh.version == 5
    if domain == "admin":
        assert fresh.claimed_by == "6"
        assert [item.order_version for item in fresh.timeline] == [3, 4, 5]
        assert fresh.receiver is None and fresh.delivery_target is None
        assert not fresh.can_ship and not fresh.can_complete
        user.account_id = "6"
        fresh = await detail(3)
        assert fresh.can_ship == (mode == "EXPRESS")
        assert fresh.can_complete == (mode == "MANUAL")
    assert (fresh.receiver is not None) == (mode == "EXPRESS")
    assert (fresh.delivery_target is not None) == (mode == "MANUAL")


@pytest.mark.parametrize("domain", ["admin", "member"])
async def test_review_during_detail_requires_fresh_order_version(query, engine, domain):
    query.security.require.return_value.domain = domain

    async def during_payment(first):
        assert first.version == 5
        async with AsyncSession(engine) as session, session.begin():
            order_row = await session.get(TradeOrderDO, 1)
            row = await session.get(TradeRefundDO, 32)
            row.version += 1
            row.state = "REJECTED"
            row.reviewer_id = 5
            row.reviewed_at = NOW
            row.review_note = "未验收"
            order_row.version += 1
            session.add(
                TradeOrderLogDO(
                    id=206,
                    order_id=1,
                    order_version=6,
                    action="REJECT",
                    refund_id=32,
                    from_state="TO_FULFILL",
                    to_state="TO_FULFILL",
                    actor_type="ADMIN",
                    actor_id=5,
                    occurred_at=NOW,
                    create_time=NOW,
                    update_time=NOW,
                )
            )
        return PAY

    query._payment = during_payment
    detail, identifier = (query.refund, 32) if domain == "admin" else (query.member_order, 1)
    with pytest.raises(ServiceException) as error:
        await detail(identifier)
    assert error.value.error_code == Errors.VERSION_CONFLICT
    query._payment = AsyncMock(return_value=PAY)
    fresh = await detail(identifier)
    if domain == "admin":
        assert (fresh.order_version, fresh.refund_version, fresh.state) == (6, 2, "REJECTED")
        assert not fresh.can_approve and not fresh.can_reject
    else:
        assert (fresh.version, fresh.refund_state, fresh.refunds[0].review_note) == (
            6,
            "REJECTED",
            "未验收",
        )


@pytest.mark.parametrize("key", ["trade.auto_receive_days", "trade.self_refund_days"])
async def test_deadline_config_requires_canonical_infra_values(key):
    query = TradeQueryServiceImpl()
    query.config = AsyncMock(spec=ConfigApi)
    for value in (
        None,
        True,
        7,
        2.5,
        [],
        "",
        " 7",
        "7\n",
        "01",
        "+1",
        "-2",
        "0",
        "91",
        "100",
        "1.0",
        "７",
    ):
        query.config.get_value.return_value = value
        with pytest.raises(ServiceException) as error:
            await query.days(key)
        assert error.value.error_code == GlobalErrorCodeConstants.ERROR_CONFIGURATION
    for value in ("1", "9", "10", "89", "90"):
        query.config.get_value.return_value = value
        assert await query.days(key) == int(value)
        query.config.get_value.assert_awaited_with("system", key)


async def test_current_deadlines_change_in_flight_order_and_refund_eligibility(query, engine):
    completed = datetime.now(UTC).replace(tzinfo=None, microsecond=0) - timedelta(days=8)
    shipped = completed - timedelta(days=2)
    original = shipped + timedelta(days=14)
    fields = dict(
        claimed_by=5,
        claimed_at=shipped,
        carrier="快递",
        tracking_no="T01",
        shipped_at=shipped,
        auto_receive_at=original,
    )
    async with AsyncSession(engine) as session, session.begin():
        session.add_all(
            [
                order(4, 11, state="SHIPPED", next_check_at=shipped, **fields),
                order(5, 11, state="COMPLETED", completed_at=completed, **fields),
            ]
        )
    query._payment = AsyncMock(return_value=PAY)
    query.config = AsyncMock(spec=ConfigApi)
    values = {"trade.auto_receive_days": "1", "trade.self_refund_days": "7"}

    def current(module, key):
        assert module == "system"
        return values[key]

    query.config.get_value.side_effect = current
    for auto, after_sale in [(1, 7), (90, 9), (10, 1)]:
        values["trade.auto_receive_days"] = str(auto)
        values["trade.self_refund_days"] = str(after_sale)
        expected = (shipped + timedelta(days=auto)).isoformat()
        query.security.require.return_value.domain = "admin"
        assert (await query.order(4)).auto_receive_at == expected
        query.security.require.return_value.domain = "member"
        assert (await query.member_order(4)).auto_receive_at == expected
        finished = await query.member_order(5)
        assert finished.auto_receive_at == original.isoformat()
        assert finished.can_apply_refund == (after_sale > 8)
    values["trade.auto_receive_days"] = "0"
    values["trade.self_refund_days"] = "91"
    for identifier in (4, 5):
        with pytest.raises(ServiceException) as error:
            await query.member_order(identifier)
        assert error.value.error_code == GlobalErrorCodeConstants.ERROR_CONFIGURATION


async def test_get_endpoints_validate_http_and_disable_cache(query):
    app = FastAPI()
    for router in routers:
        app.include_router(router)
    app.state.application_context = SimpleNamespace(container=Mock())
    app.state.application_context.container.get.return_value = query
    query._payment = AsyncMock(return_value=PAY)
    async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as client:
        for domain in ("member", "admin"):
            query.security.require.return_value.domain = domain
            for sample in json.loads((CONTRACTS / f"{domain}.json").read_text("utf-8")):
                if sample["method"] != "GET" or "/trade/" not in sample["path"]:
                    continue
                path = sample["path"]
                params = sample["request"]
                if path.endswith("/get"):
                    params = {"id": "32" if "/refund/" in path else "1"}
                result = await client.get(path, params=params)
                assert result.status_code == 200 and result.json()["code"] == 0
                assert result.headers["cache-control"] == "no-store"
                assert (await client.get(path, params=params | {"extra": "1"})).status_code == 422
                assert (await client.get(path)).status_code == 422
        for pair in (
            [NOW.isoformat()],
            [NOW.isoformat(), NOW.isoformat() + "Z"],
            [NOW.isoformat(), "2026-01-01T00:00:00"],
        ):
            result = await client.get(
                "/admin-api/trade/order/page", params=FILTERS | {"createTime": pair}
            )
            assert result.status_code == 422
        query.security.require.return_value.domain = "member"
        response = await client.get(
            "/app-api/trade/order/page", params={"page": 1, "pageSize": 10, "memberId": "22"}
        )
        assert response.status_code == 422


@pytest.mark.parametrize(
    "mode,grant", [("EXPRESS", Perm.ORDER_SHIP), ("MANUAL", Perm.ORDER_COMPLETE)]
)
def test_claimant_only_and_approval_evidence_masked(mode, grant):
    row = order(1, 11, state="FULFILLING", claimed_by=5, claimed_at=NOW, fulfillment_type=mode)
    if mode == "MANUAL":
        row.delivery_target = "开通对象"
        row.quantity = 1
        row.unit_price_fen = 1400
    state = TradeState(row, PAY, None)
    log = TradeOrderLogDO(
        order_version=2,
        action="APPROVE",
        from_state="SHIPPED",
        to_state="SHIPPED",
        actor_type="ADMIN",
        actor_id=5,
        refund_id=32,
        reason="保密验收凭据",
        occurred_at=NOW,
    )
    for account, permissions, visible in [
        (5, {Perm.ORDER_QUERY, grant}, True),
        (5, {Perm.ORDER_QUERY}, False),
        (6, {Perm.ORDER_QUERY, grant}, False),
    ]:
        operator = Operator("ADMIN", account, frozenset(permissions), None)
        detail = view.admin_detail(
            state, operator, [log], {}, {5: "渡山助理"}, auto_receive_at=None
        )
        assert (detail.receiver is not None) == (visible and mode == "EXPRESS")
        assert (detail.delivery_target is not None) == (visible and mode == "MANUAL")
        assert detail.timeline[0].reason is None and not detail.can_release
        assert detail.claimed_by_name == detail.timeline[0].actor_name == "渡山助理"
        assert (detail.can_ship or detail.can_complete) == visible
    delegated = Operator(
        "ADMIN",
        6,
        frozenset(
            {Perm.ORDER_QUERY, Perm.ORDER_RELEASE, Perm.ORDER_HANDOVER, Perm.ORDER_CLAIM, grant}
        ),
        None,
    )
    detail = view.admin_detail(state, delegated, [], {}, {}, auto_receive_at=None)
    assert detail.can_release and not detail.can_ship and not detail.can_complete
    assert detail.receiver is None and detail.delivery_target is None


@pytest.mark.parametrize("status", ["REQUESTED", "REJECTED", "APPROVED", "SUCCESS"])
def test_member_never_receives_approval_note_or_evidence(status):
    row = refund(31, status)
    row.evidence_ref = "内部凭据"
    if status in ("APPROVED", "SUCCESS"):
        row.review_note = "批准备注"
    result = view.member_refund(row, None)
    assert result.review_note == ("驳回原因" if status == "REJECTED" else None)
    assert "内部凭据" not in result.model_dump_json() and "批准备注" not in result.model_dump_json()


def test_approved_actions_require_positive_payment_facts():
    state = TradeState(order(1, 11), PAY, "APPROVED")
    row = refund(31, "APPROVED")
    row.approved_pay_version = 3
    grants = frozenset(Perm.RETRY)
    assert view.refund_detail(state, row, None, grants, None).can_resume
    for status in ("FAILED", "SUCCESS", "SENDING", "UNKNOWN", "PREPARED", "PROCESSING"):
        pay = PayRefundRespDTO(
            id=3,
            order_id=101,
            biz_refund_no=row.biz_refund_no,
            amount_fen=1400,
            currency="CNY",
            reason_code="CUSTOMER_REQUEST",
            state=status,
            refunded_at=NOW if status == "SUCCESS" else None,
            version=4,
        )
        result = view.refund_detail(state, row, pay, grants, None)
        assert not result.can_resume and result.can_retry == (status == "FAILED")
        assert result.pay_refund_id == "3" and result.pay_refund_version == 4
        assert not view.refund_detail(state, row, pay, frozenset(Perm.PAYOUT), None).can_retry
