import asyncio
from datetime import timedelta
from types import SimpleNamespace
from unittest.mock import AsyncMock

import pytest
import pytest_asyncio
from fastapi import Response
from pydantic import ValidationError
from sqlalchemy import column, func, select, table
from test_concurrency import race
from test_recovery import fail_transaction
from test_trade import denied
from trade_consumer import TradeConsumer

from framework.common.enums import ApplicationEnvironmentEnum
from framework.common.exception import ConfigurationException, ErrorCode, ServiceException
from framework.starter_database.exception.transaction_outcome import TransactionOutcome
from framework.starter_database.public import DatabaseErrorCodes, DatabaseException
from framework.starter_security.public import SecurityException
from module_pay.config.pay_settings import PaySettings
from module_pay.config.pay_startup import PayStartup
from module_pay.controller.admin.app.vo.pay_app_page_req_vo import PayAppPageReqVO
from module_pay.controller.admin.app.vo.pay_status_req_vo import PayStatusReqVO
from module_pay.controller.admin.channel.vo.pay_channel_create_req_vo import PayChannelCreateReqVO
from module_pay.controller.admin.channel.vo.pay_channel_page_req_vo import PayChannelPageReqVO
from module_pay.controller.admin.channel.vo.pay_channel_update_req_vo import PayChannelUpdateReqVO
from module_pay.controller.admin.demo_order.vo.pay_demo_order_page_req_vo import (
    PayDemoOrderPageReqVO,
)
from module_pay.controller.admin.order.order_controller import OrderController
from module_pay.controller.admin.order.vo.mock_pay_req_vo import MockPayReqVO
from module_pay.controller.admin.order.vo.pay_order_page_req_vo import PayOrderPageReqVO
from module_pay.controller.admin.refund.refund_controller import RefundController
from module_pay.controller.admin.refund.vo.pay_refund_create_req_vo import PayRefundCreateReqVO
from module_pay.controller.admin.refund.vo.pay_refund_page_req_vo import PayRefundPageReqVO
from module_pay.controller.app.order.vo.pay_page_req_vo import PayPageReqVO
from module_pay.controller.app.order.vo.pay_submit_req_vo import PaySubmitReqVO
from module_pay.controller.app.order.vo.pay_version_req_vo import PayVersionReqVO
from module_pay.dal.dataobject.pay_app_do import PayAppDO
from module_pay.definitions.constants.error_code_constants import ErrorCodeConstants as Errors
from module_pay.service.pay_config_service_impl import PayConfigServiceImpl
from module_pay.spi.workload.pay_workload_capabilities import PayWorkloadCapabilities

BIZ = "A" * 32
KEY = "C" * 32
REASON = "CUSTOMER_REQUEST"
PERMISSIONS = {
    "trade:order:query",
    "trade:refund:query",
    "trade:refund:review",
    "pay:order:query",
    "pay:refund:query",
    "pay:refund:create",
}


@pytest_asyncio.fixture
async def dual(trade):
    t = trade
    t.consumer = TradeConsumer()
    t.consumer.ledger = t.ledger
    t.config = PayConfigServiceImpl()
    t.config.ledger = t.ledger
    t.config.jobs = SimpleNamespace(enabled=True)
    t.config.handlers = t.refunds.handlers = t.notices.handlers = [t.handler, t.consumer]
    async with t.db.transaction():
        app = await t.ledger.apps.insert(PayAppDO(app_code="TRADE", name="商城", status=0))
        t.app_id = app.id
    t.binding = PayChannelCreateReqVO(
        appId=str(t.app_id), product="MOCK", credentialRef="LOCAL_MOCK"
    )
    channel = await t.config.create_channel(t.binding)
    t.channel_id = int(channel.id)
    await t.config.update_channel(PayStatusReqVO(id=channel.id, version=1, status=1))
    await t.config.update_app(PayStatusReqVO(id=str(t.app_id), version=1, status=1))
    return t


async def create(t, key=BIZ, member_id=201):
    with t.member(), t.db.scope(account_id="201"):
        async with t.db.transaction():
            return await t.order_api.create_order(
                "TRADE", key, member_id, "商城订单" + key, 12345, "CNY"
            )


async def waiting(t):
    order = await create(t)
    with t.member():
        result = await t.orders.submit(
            PaySubmitReqVO(
                orderId=str(order.order_id),
                version=order.version,
                product="MOCK",
                requestKey="B" * 32,
            )
        )
    return MockPayReqVO(
        id=str(order.order_id), attemptId=str(result.attempt_id), version=result.version
    )


async def paid(t):
    req = await waiting(t)
    await t.orders.mock_pay(req)
    assert await t.dispatch() == 1
    order = await t.order_api.get_order("TRADE", req.id, False)
    assert order.has_applied_receipt and order.state == "PAID"
    t.consumer.approved = (req.id, BIZ, 201, KEY, 12345, "CNY", REASON)
    return order


def refund(t, order, reason=REASON):
    return t.refund_api.create_refund(
        "TRADE", order.order_id, KEY, order.amount_fen, reason, order.version
    )


async def failed(t, order, monkeypatch):
    async def reject(request):
        t.channel.refunds.append(request)
        unknown = await t.channel.query_refund(request)
        return unknown.model_copy(
            update=dict(
                result="REJECTED", verified=frozenset({"MOCK"}), failure="PROVIDER_REJECTED"
            )
        )

    with monkeypatch.context() as m:
        m.setattr(t.channel, "refund", reject)
        result = await refund(t, order)
    assert result.state == "FAILED"
    return result


async def test_dual_startup_validates_disabled_bindings_and_all_consumers(dual):
    t = dual
    startup = PayStartup()
    startup.settings = t.ledger.settings
    startup.environment = ApplicationEnvironmentEnum.DEVELOPMENT
    startup.database = t.db.settings.model_copy(update={"snowflake_machine_id": 674})
    startup.security = SimpleNamespace(
        enabled=True, domains={"admin", "member"}, application_id="test"
    )
    startup.jobs = t.config.jobs
    startup.policy = PayWorkloadCapabilities()
    startup.policy.bootstrap = SimpleNamespace(
        get_bound_snapshot=lambda: ({"modules": {"enabled": ("pay", "trade")}}, {})
    )
    identity = SimpleNamespace(capabilities=set(startup.policy.capabilities()))
    startup.workloads = SimpleNamespace(authenticate=AsyncMock(return_value=identity))
    startup.validators = []
    startup.handlers = [t.consumer, t.handler]
    await startup.validate()
    apps = await t.ledger.apps.registered()
    channels = await t.ledger.channels.registered()
    demo = await t.ledger.apps.by_code("DEMO")
    for rows in (apps + [demo], apps + [PayAppDO(id=1, app_code="OTHER", status=0)], [demo]):
        with pytest.raises(ConfigurationException):
            startup.validate_bindings(rows, channels)
    with pytest.raises(ConfigurationException):
        startup.validate_bindings(apps, channels + [channels[0]])
    with pytest.raises(ConfigurationException):
        startup.validate_consumer([t.handler, t.consumer, t.consumer])
    with pytest.raises(ConfigurationException):
        startup.validate_consumer([t.handler, SimpleNamespace(app_code="OTHER")])
    await t.update(t.ledger.apps, demo.id, status=0)
    startup.jobs.enabled = False
    with pytest.raises(ConfigurationException, match="job.enabled"):
        await startup.validate()
    await t.update(t.ledger.apps, t.app_id, status=0)
    startup.handlers = [t.handler]
    with pytest.raises(ConfigurationException, match="pay.notice"):
        await startup.validate()
    startup.handlers = [t.handler, t.consumer]
    await t.update(t.ledger.channels, t.channel_id, status=0, merchant_no="WRONG")
    with pytest.raises(ConfigurationException, match="identity"):
        await startup.validate()


async def test_admin_pages_batch_display_names_and_keep_member_contracts(dual, monkeypatch):
    t = dual
    demo_refund = await t.demo.refund(await t.paid())
    assert demo_refund.member_nickname == "渡山" and demo_refund.app_name == "示例"
    await t.dispatch()
    order = await paid(t)
    trade_refund = await refund(t, order)
    await t.demo.create(t.create.model_copy(update={"request_key": "D" * 32, "member_id": 202}))
    demo = await t.ledger.apps.by_code("DEMO")
    await t.update(t.ledger.apps, demo.id, name="门店收款")
    names = AsyncMock(wraps=t.ledger.apps.names)
    monkeypatch.setattr(t.ledger.apps, "names", names)
    users = t.query.members.get_user_map
    users.return_value[202] = SimpleNamespace(nickname=None)
    users.reset_mock()
    page = dict(page=1, pageSize=10)
    orders = await t.query.order_page(PayOrderPageReqVO(**page))
    assert {(r.app_name, r.member_nickname) for r in orders.items} == {
        ("门店收款", "渡山"),
        ("门店收款", None),
        ("商城", "渡山"),
    }
    users.assert_awaited_once_with({201, 202})
    names.assert_awaited_once_with({demo.id, t.app_id})
    users.reset_mock()
    names.reset_mock()
    refunds = await t.query.refund_page(PayRefundPageReqVO(**page))
    assert {(r.app_name, r.member_id, r.member_nickname) for r in refunds.items} == {
        ("门店收款", "201", "渡山"),
        ("商城", "201", "渡山"),
    }
    users.assert_awaited_once_with({201})
    names.assert_awaited_once_with({demo.id, t.app_id})
    names.reset_mock()
    channels = await t.config.channels(PayChannelPageReqVO(**page))
    assert {r.app_name for r in channels.items} == {"门店收款", "商城"}
    names.assert_awaited_once_with({demo.id, t.app_id})
    users.reset_mock()
    demos = await t.demo.page(PayDemoOrderPageReqVO(**page))
    assert {r.member_id: r.member_nickname for r in demos.items} == {"201": "渡山", "202": None}
    users.assert_awaited_once_with({201, 202})
    users.return_value = {}  # 注销后历史详情仍可查看。
    detail = await t.query.order(t.order)
    assert detail.member_nickname is None and detail.refund.app_name == "门店收款"
    assert (await t.query.refund(trade_refund.id)).member_nickname is None
    with t.member():
        member_order = await t.query.member_order(t.order)
        member_refund = await t.query.member_refund(int(demo_refund.id))
    for record in (member_order, member_refund, order, trade_refund):
        assert (
            not {"memberNickname", "appName", "member_nickname", "app_name"}
            & record.model_dump().keys()
        )


async def test_business_scope_and_cashier_products(dual):
    t = dual
    apps = await t.config.apps(PayAppPageReqVO(page=1, pageSize=10))
    assert {r.app_code for r in apps.items} == {"DEMO", "TRADE"}
    await denied(t.config.create_channel(t.binding), Errors.PRODUCT_ALREADY_BOUND)
    await t.new()
    await t.second_channel()
    await denied(create(t, member_id=202), Errors.NOT_FOUND)
    with pytest.raises(SecurityException):
        await t.order_api.create_order("TRADE", BIZ, 201, "商城订单" + BIZ, 12345, "CNY")
    with t.member():
        with pytest.raises(RuntimeError, match="transaction_required"):
            await t.order_api.lock_business("TRADE", BIZ)
        async with t.db.transaction():
            assert await t.order_api.lock_business("TRADE", BIZ) is None
            await denied(
                t.order_api.create_order("TRADE", BIZ, 201, "自选标题", 12345, "CNY"),
                Errors.FACT_MISMATCH,
            )
    order = await create(t)
    with t.member():
        page = await t.query.member_page(PayPageReqVO(page=1, pageSize=10))
        assert {int(row.id): set(row.products) for row in page.items} == {
            t.order: {"MOCK", "ALI_PC"},
            order.order_id: {"MOCK"},
        }
        async with t.db.transaction():
            assert await t.order_api.lock_business("TRADE", BIZ) == order
            assert await t.order_api.get_order("TRADE", order.order_id, True) == order
        with pytest.raises(RuntimeError, match="transaction_required"):
            await t.order_api.get_order("TRADE", order.order_id, True)
        await denied(t.order_api.get_order("DEMO", order.order_id, False), Errors.NOT_FOUND)
        with pytest.raises(ValidationError):
            await t.order_api.get_order("BAD", order.order_id, False)
    with t.member("202"):
        await denied(t.order_api.get_order("TRADE", order.order_id, False), Errors.NOT_FOUND)
        await denied(t.order_api.close_order("TRADE", order.order_id, 1), Errors.NOT_FOUND)
        async with t.db.transaction():
            await denied(t.order_api.lock_business("TRADE", BIZ), Errors.NOT_FOUND)
    t.job.audience = "module_trade"
    for cap in ("trade.order.receive", "trade.order.reconcile"):
        t.job.capabilities = {cap}
        assert await t.order_api.get_order("TRADE", order.order_id, False) == order
        with pytest.raises(SecurityException):
            await t.order_api.get_order("DEMO", t.order, False)
    t.job.capabilities = {"trade.order.receive", "trade.order.reconcile"}
    with pytest.raises(SecurityException):
        await t.order_api.get_order("TRADE", order.order_id, False)
    t.job.capabilities = set()
    await t.update(t.ledger.channels, t.channel_id, status=0)
    await denied(create(t, "F" * 32), Errors.CHANNEL_UNAVAILABLE)
    await t.update(t.ledger.apps, t.app_id, status=0)
    await denied(create(t, "F" * 32), Errors.APP_DISABLED)
    assert await create(t) == order
    with t.member():
        assert not (await t.query.member_order(order.order_id)).can_submit
        assert (await t.query.member_order(t.order)).can_submit
    assert await t.count("orders", "demos") == [2, 1]


async def test_order_mock_route_close_and_callback_isolation(dual):
    t = dual
    req = await waiting(t)
    raw = dict(id=str(req.id), attemptId=str(req.attempt_id), version=req.version)
    with pytest.raises(ValidationError):
        MockPayReqVO(**raw, appCode="TRADE")
    with t.member(), pytest.raises(SecurityException):
        await t.orders.mock_pay(req)
    await denied(
        t.orders.mock_pay(req.model_copy(update={"attempt_id": 1})), Errors.MOCK_MARK_DENIED
    )
    await denied(t.orders.mock_pay(req.model_copy(update={"version": 1})), Errors.VERSION_CONFLICT)
    version = PayVersionReqVO(id=str(req.id), version=req.version)
    await denied(OrderController.close(Response(), version, t.query, t.orders), Errors.NOT_FOUND)
    async with t.db.transaction():
        for op in (t.order_api.close_order("TRADE", req.id, req.version), t.orders.mock_pay(req)):
            with pytest.raises(DatabaseException) as exc:
                await op
            assert exc.value.error_code == DatabaseErrorCodes.OPERATION_FORBIDDEN
    assert await t.count("receipts", "notices") == [0, 0]
    result = await OrderController.mock_pay(Response(), req, t.query, t.orders)
    assert result.data.state == "PAID" and result.data.receipts[0].trade_no == f"M{req.attempt_id}"
    assert (await OrderController.mock_pay(Response(), req, t.query, t.orders)).data == result.data
    request = t.channel.submits[0]
    fact = await t.channel.query(request)
    assert await t.receiver.accept_payment(fact) == "DUPLICATE"
    demo_app = await t.ledger.apps.by_code("DEMO")
    for wrong in ({"app_id": demo_app.id}, {"merchant_no": "WRONG"}, {"gateway_app_id": "OTHER"}):
        other = fact.model_copy(update={"binding": fact.binding.model_copy(update=wrong)})
        assert await t.receiver.accept_payment(other) == "REJECTED"
    await t.waiting()
    await denied(
        t.orders.mock_pay(
            MockPayReqVO(id=str(t.order), attemptId=str(t.mark.attempt_id), version=2)
        ),
        Errors.MOCK_MARK_DENIED,
    )
    assert await t.count("receipts", "notices") == [1, 1]
    other = await create(t, "F" * 32)
    closed = await t.order_api.close_order("TRADE", other.order_id, other.version)
    assert (
        closed.state == "CLOSED" and closed.closed_at is not None and not closed.has_applied_receipt
    )
    t.ledger.auth.has_permissions.assert_awaited_with(
        "pay:order:query", "pay:order:close", "trade:order:query", "trade:order:cancel"
    )


async def test_stopped_app_replay_uses_original_order_receipt_and_handler(dual):
    t = dual
    demo_body = await t.paid()
    demo_refund = await t.demo.refund(demo_body)
    await t.dispatch()
    assert not t.consumer.probes and not t.consumer.checks
    order = await paid(t)
    await t.update(t.ledger.apps, t.app_id, status=0)
    await t.update(t.ledger.channels, t.channel_id, status=0)
    assert await t.refund_api.get_by_business("TRADE", KEY) is None
    assert (await t.refund_api.get_by_business("DEMO", KEY)).id == int(demo_refund.id)
    result = await refund(t, order)
    assert result.state == "SUCCESS" and result.reason_code == REASON
    assert t.consumer.checks == [t.consumer.approved] * 2
    assert await t.refund_api.get_by_business("TRADE", KEY) == result
    assert await refund(t, order) == result
    await denied(refund(t, order, "ORDER_ERROR"), Errors.KEY_CONFLICT)
    t.user.account_id = "102"
    await denied(refund(t, order), Errors.KEY_CONFLICT)
    assert await t.refund_api.get_refund("TRADE", result.id) == result
    await denied(t.refund_api.get_refund("DEMO", result.id), Errors.NOT_FOUND)
    with t.member():
        assert await t.refund_api.get_by_business("TRADE", KEY) == result
    with t.member("202"):
        await denied(t.refund_api.get_by_business("TRADE", KEY), Errors.NOT_FOUND)
        await denied(t.refund_api.get_refund("TRADE", result.id), Errors.NOT_FOUND)
    assert len(t.channel.refunds) == 2 and len(t.consumer.checks) == 2
    fact = await t.channel.query_refund(t.channel.refunds[-1])
    assert await t.receiver.accept_refund(fact) == "DUPLICATE"
    paid_notice = await t.ledger.notices.by_order_event(order.order_id, "PAID")
    await t.update(t.ledger.notices, paid_notice.id, state="RUNNING")
    await t.dispatch()
    notice = await t.ledger.notices.by_order_event(order.order_id, "REFUNDED")
    assert notice.state == "UNKNOWN" and notice.attempts == 0
    await t.update(t.ledger.notices, paid_notice.id, state="DONE")
    await t.update(t.ledger.notices, notice.id, next_at=t.ledger.now())
    assert await t.dispatch() == 1 and await t.dispatch() == 0
    payment, returned = t.consumer.applied.values()
    assert payment.order_id == returned.order_id == order.order_id
    assert payment.occurred_at == order.paid_at and returned.occurred_at == result.refunded_at
    assert returned.refund_id == result.id and returned.biz_refund_no == KEY
    assert await t.count("demos", "orders", "refunds", "receipts", "notices", "logs") == [
        1,
        2,
        2,
        2,
        4,
        4,
    ]


@pytest.mark.parametrize("boundary", ["prepare", "claim", "retry"])
async def test_approval_rejected_before_any_write_or_send(dual, monkeypatch, boundary):
    t = dual
    order = await paid(t)
    if boundary == "retry":
        previous = await failed(t, order, monkeypatch)
    before = len(t.channel.refunds)
    t.consumer.checks.clear()
    approval = t.consumer.approved
    if boundary == "claim":
        verify = t.consumer.verify_refund_approval

        async def revoke(*args):
            await verify(*args)
            t.consumer.approved = None

        monkeypatch.setattr(t.consumer, "verify_refund_approval", revoke)
    else:
        t.consumer.approved = None
    insert = AsyncMock(wraps=t.ledger.refunds.insert)
    change = AsyncMock(wraps=t.ledger.change_order)
    claim = AsyncMock(wraps=t.ledger.claim_send)
    invoke = AsyncMock(wraps=t.refunds._invoke)
    monkeypatch.setattr(t.ledger.refunds, "insert", insert)
    monkeypatch.setattr(t.ledger, "change_order", change)
    monkeypatch.setattr(t.ledger, "claim_send", claim)
    monkeypatch.setattr(t.refunds, "_invoke", invoke)
    if boundary == "retry":
        op = t.refund_api.retry_refund("TRADE", previous.id, previous.version)
    else:
        op = refund(t, order)
    await denied(op, Errors.NOT_REFUNDABLE)
    claim.assert_not_awaited()
    invoke.assert_not_awaited()
    assert len(t.channel.refunds) == before
    assert t.consumer.checks == [approval] * (2 if boundary == "claim" else 1)
    current = await t.refund_api.get_by_business("TRADE", KEY)
    main = await t.order_api.get_order("TRADE", order.order_id, False)
    if boundary == "claim":
        assert insert.await_count == change.await_count == 1
        assert main.state == "REFUNDING" and main.version == order.version + 1
        assert current.state == "PREPARED" and current.version == 1
        assert await refund(t, order) == current
    else:
        insert.assert_not_awaited()
        change.assert_not_awaited()
        assert main.state == "PAID"
        if boundary == "retry":
            assert current == previous
        else:
            assert current is None and main == order


async def test_approval_facts_permissions_and_admin_bypass(dual):
    t = dual
    order = await paid(t)
    req = PayRefundCreateReqVO(
        orderId=str(order.order_id),
        bizRefundNo=KEY,
        amountFen=12345,
        reasonCode=REASON,
        version=order.version,
    )
    await denied(RefundController.create(Response(), req, t.query, t.refund_api), Errors.NOT_FOUND)
    async with t.db.transaction():
        with pytest.raises(DatabaseException) as exc:
            await refund(t, order)
        assert exc.value.error_code == DatabaseErrorCodes.OPERATION_FORBIDDEN
    with t.member(), pytest.raises(SecurityException):
        await refund(t, order)
    t.ledger.auth.has_permissions.return_value = False
    with pytest.raises(SecurityException):
        await refund(t, order)
    assert set(t.ledger.auth.has_permissions.await_args.args) == PERMISSIONS
    t.ledger.auth.has_permissions.return_value = True
    t.refunds.handlers = [t.handler]
    with pytest.raises(ConfigurationException, match="pay.notice"):
        await refund(t, order)
    t.refunds.handlers = [t.handler, t.consumer]
    await t.new()
    token = t.refunds.demo_request.set(await t.refund_body())
    try:
        await denied(refund(t, order), Errors.DEMO_CONFLICT)
    finally:
        t.refunds.demo_request.reset(token)
    assert not t.consumer.checks
    await denied(refund(t, order, "ORDER_ERROR"), Errors.FACT_MISMATCH)
    await denied(refund(t, order.model_copy(update={"amount_fen": 1})), Errors.FACT_MISMATCH)
    await denied(refund(t, order.model_copy(update={"version": 1})), Errors.VERSION_CONFLICT)
    notice = await t.ledger.notices.by_order_event(order.order_id, "PAID")
    await t.update(t.ledger.notices, notice.id, state="RUNNING")
    await denied(refund(t, order), Errors.NOT_REFUNDABLE)
    await t.update(t.ledger.notices, notice.id, state="DONE")
    _, receipt = await t.ledger.paid(await t.ledger.order(order.order_id))
    await t.update(t.ledger.receipts, receipt.id, merchant_no="WRONG")
    await denied(refund(t, order), Errors.FACT_MISMATCH)
    assert await t.count("refunds") == [0] and not t.channel.refunds
    assert await t.order_api.get_order("TRADE", order.order_id, False) == order


async def test_retry_original_approved_intent_only(dual, monkeypatch):
    t = dual
    order = await paid(t)
    row = await failed(t, order, monkeypatch)
    req = PayVersionReqVO(id=str(row.id), version=row.version)
    await denied(RefundController.retry(Response(), req, t.query, t.refunds), Errors.NOT_FOUND)
    async with t.db.transaction():
        with pytest.raises(DatabaseException):
            await t.refund_api.retry_refund("TRADE", row.id, row.version)
    t.ledger.auth.has_permissions.return_value = False
    with pytest.raises(SecurityException):
        await t.refund_api.retry_refund("TRADE", row.id, row.version)
    assert set(t.ledger.auth.has_permissions.await_args.args) == PERMISSIONS | {"pay:refund:retry"}
    t.ledger.auth.has_permissions.return_value = True
    await denied(
        t.refund_api.retry_refund("TRADE", row.id, row.version - 1), Errors.VERSION_CONFLICT
    )
    assert len(t.channel.refunds) == 1
    t.user.account_id = "102"
    result = await t.refund_api.retry_refund("TRADE", row.id, row.version)
    assert result.id == row.id and result.state == "SUCCESS"
    assert t.consumer.checks == [t.consumer.approved] * 3
    assert len(t.channel.refunds) == 2 and t.channel.refunds[0] == t.channel.refunds[1]
    await denied(t.refund_api.retry_refund("TRADE", row.id, result.version), Errors.RETRY_DENIED)


@pytest.mark.parametrize("at", ["prepare", "claim"])
async def test_unknown_commit_never_resends(dual, monkeypatch, at):
    t = dual
    order = await paid(t)
    fail_transaction(t.db, monkeypatch, TransactionOutcome.UNKNOWN, skip=int(at == "claim"))
    result = await refund(t, order)
    assert result.state == ("PREPARED" if at == "prepare" else "FAILED")
    assert await t.refund_api.get_by_business("TRADE", KEY) == result
    assert await refund(t, order) == result
    assert not t.channel.refunds


async def test_dispatch_retry_and_stale_takeover_use_business_facts(dual, monkeypatch):
    t = dual
    req = await waiting(t)
    await t.orders.mock_pay(req)
    with monkeypatch.context() as m:
        m.setattr(t.consumer, "handle", AsyncMock(side_effect=TimeoutError))
        await t.dispatch()
    notice = await t.ledger.notices.by_order_event(req.id, "PAID")
    assert notice.state == "RETRY" and len(t.consumer.probes) == 3
    await t.notices.retry(PayVersionReqVO(id=str(notice.id), version=notice.version))
    assert len(t.consumer.probes) == 4
    updated = await t.ledger.notices.by_id(notice.id)
    claim = await t.notices._claim(updated)
    assert len(t.consumer.probes) == 5
    with monkeypatch.context() as m:
        m.setattr(t.notices, "_finish", AsyncMock(side_effect=TimeoutError))
        t.job.capabilities = {"pay.notice.dispatch"}
        with pytest.raises(TimeoutError):
            await t.notices._consume(claim)
        t.job.capabilities = set()
    # 替身保留已消费事实，模拟接管时发现原事件已入账。
    assert len(t.consumer.applied) == 1
    await t.update(t.ledger.notices, claim.id, lease_until=t.ledger.now() - timedelta(seconds=1))
    await t.dispatch()
    done = await t.ledger.notices.by_id(claim.id)
    assert done.state == "DONE" and len(t.consumer.applied) == 1
    assert t.consumer.probes == [done.event_no] * 7
    assert (await t.ledger.logs.by_attempt(done.id, done.attempts)).outcome == "committed"


@pytest.mark.parametrize("stage", ["is_applied", "after_claim", "handle"])
async def test_conflicting_trade_fact_is_not_retried(dual, monkeypatch, stage):
    t = dual
    req = await waiting(t)
    await t.orders.mock_pay(req)
    conflict = ErrorCode(
        code=1_008_004_000, description="核账", message_key="trade.error.fact_mismatch"
    )
    if stage == "after_claim":
        probe = AsyncMock(
            side_effect=[False, ServiceException(conflict), ServiceException(conflict)]
        )
        monkeypatch.setattr(t.consumer, "is_applied", probe)
    else:
        monkeypatch.setattr(t.consumer, stage, AsyncMock(side_effect=ServiceException(conflict)))
    assert await t.dispatch() == 1 and await t.dispatch() == 0
    notice = await t.ledger.notices.by_order_event(req.id, "PAID")
    assert (notice.state, notice.last_code) == ("DEAD", "FACT_MISMATCH")
    assert (await t.ledger.logs.by_attempt(notice.id, 1)).result_code == "FACT_MISMATCH"
    assert not t.consumer.applied


@pytest.mark.parametrize("trade", ["mysql"], indirect=True)
async def test_concurrent_trade_refund_replays_same_key(dual):
    t = dual
    order = await paid(t)
    first, second = await race(t, refund(t, order), refund(t, order))
    assert first.id == second.id
    assert "SUCCESS" in (first.state, second.state)
    assert await t.count("refunds") == [1]
    assert len(t.channel.refunds) == 1
    assert t.consumer.checks == [t.consumer.approved] * 2


async def test_missing_demo_reference_does_not_block_trade_refund(dual, monkeypatch):
    t = dual
    ledger = t.ledger
    body = await t.paid()
    order = await paid(t)
    with monkeypatch.context() as m:
        # 模拟渠道已退款，但响应丢失，本地只能按原号查证。
        m.setattr(t.channel, "parse_notify", AsyncMock(side_effect=TimeoutError))
        demo = await t.demo.refund(body)
        other = await refund(t, order)
    assert demo.state == other.state == "UNKNOWN"
    sent = list(t.channel.refunds)
    assert len(sent) == 2
    channel = await ledger.channels.by_id(sent[0].payment.binding.channel_id)
    stale = ledger.settings
    rotated = stale.credentials[0].model_copy(update={"credential_ref": "ROTATED"})
    current = PaySettings.model_validate(dict(stale, credentials=(*stale.credentials, rotated)))
    ledger.settings = current
    await t.config.update_channel(
        PayChannelUpdateReqVO(id=str(channel.id), version=channel.version, credentialRef="ROTATED")
    )
    ledger.settings = stale
    now = (await ledger.refunds.by_id(other.id)).next_check_at
    await t.update(ledger.refunds, int(demo.id), next_check_at=now - timedelta(seconds=1))
    monkeypatch.setattr(ledger, "now", lambda: now)
    due = await ledger.refunds.due(now, ledger.settings.scan_batch_size)
    assert [row.id for row in due] == [int(demo.id), other.id]
    query = AsyncMock(wraps=t.channel.query_refund)
    monkeypatch.setattr(t.channel, "query_refund", query)
    t.job.capabilities = {"pay.refund.sync"}
    assert await t.refunds.sweep() == 2
    query.assert_awaited_once_with(sent[1])
    assert (await ledger.refunds.by_id(other.id)).state == "SUCCESS"
    assert (await ledger.order(order.order_id)).state == "REFUNDED"
    assert (await ledger.notices.by_order_event(order.order_id, "REFUNDED")).refund_id == other.id
    deferred = await ledger.refunds.by_id(int(demo.id))
    assert (deferred.state, deferred.last_code) == ("UNKNOWN", "BINDING_INVALID")
    assert deferred.lease_token is None and deferred.lease_until is None
    assert deferred.next_check_at > now and deferred.check_count == due[0].check_count + 1
    assert deferred.out_refund_no == sent[0].out_refund_no
    assert (await ledger.order(t.order)).state == "REFUNDING"
    assert await t.refunds.sweep() == 0
    t.channel.settings = ledger.settings = current
    now = deferred.next_check_at
    assert await t.refunds.sweep() == 1
    assert (await ledger.refunds.by_id(int(demo.id))).state == "SUCCESS"
    assert (
        query.await_count == 2 and query.await_args.args[0].out_refund_no == sent[0].out_refund_no
    )
    assert t.channel.refunds == sent


@pytest.mark.parametrize("fault", ["manual", "channel", "receipt", "database"])
async def test_refund_sync_propagates_non_rotation_failures(dual, monkeypatch, fault):
    t = dual
    ledger = t.ledger
    order = await paid(t)
    with monkeypatch.context() as m:
        m.setattr(t.channel, "parse_notify", AsyncMock(side_effect=TimeoutError))
        result = await refund(t, order)
    row = await ledger.refunds.by_id(result.id)
    assert row.state == "UNKNOWN"
    monkeypatch.setattr(ledger, "now", lambda: row.next_check_at)
    query = AsyncMock(wraps=t.channel.query_refund)
    monkeypatch.setattr(t.channel, "query_refund", query)
    if fault == "database":
        monkeypatch.setattr(ledger, "refund_request", AsyncMock(side_effect=DatabaseException()))
        t.job.capabilities = {"pay.refund.sync"}
        with pytest.raises(DatabaseException):
            await t.refunds.sweep()
    else:
        values = {"credential_ref": "MISSING"}
        if fault == "channel":
            values["gateway_app_id"] = "OTHER"
        if fault == "receipt":
            await t.update(ledger.receipts, row.receipt_id, merchant_no="OTHER")
        await t.update(ledger.channels, t.channel_id, **values)
        if fault == "manual":
            await denied(t.refunds.sync(row.id, row.version), Errors.BINDING_INVALID)
        else:
            t.job.capabilities = {"pay.refund.sync"}
            await denied(t.refunds.sweep(), Errors.BINDING_INVALID)
    current = await ledger.refunds.by_id(row.id)
    assert current.version == row.version and current.next_check_at == row.next_check_at
    assert current.lease_token is None and current.state == "UNKNOWN"
    query.assert_not_awaited()
    assert len(t.channel.refunds) == 1


def bind_concurrent_accounts(t, monkeypatch):
    # 两个并发请求各自使用数据库作用域中的账号，避免切换共享的 t.user。
    accounts = {t.user.account_id: t.user}
    with t.member():
        accounts[t.user.account_id] = t.user
    monkeypatch.setattr(
        t.ledger.security, "require", lambda: accounts[t.db.context.current().account_id]
    )


@pytest.mark.parametrize("trade", ["mysql"], indirect=True)
async def test_first_refund_and_purchase_replay_lock_app_first(dual, monkeypatch):
    t = dual
    order = await paid(t)
    bind_concurrent_accounts(t, monkeypatch)
    before_insert = asyncio.Event()
    insert = t.ledger.refunds.insert
    locks = table(
        "data_locks",
        column("OBJECT_SCHEMA"),
        column("OBJECT_NAME"),
        column("LOCK_STATUS"),
        column("LOCK_TYPE"),
        schema="performance_schema",
    )
    waiting = select(locks.c.OBJECT_NAME).where(
        locks.c.OBJECT_SCHEMA == func.database(),
        locks.c.LOCK_TYPE == "RECORD",
        locks.c.LOCK_STATUS == "WAITING",
    )
    blocked = []

    async def insert_after_wait(row):
        before_insert.set()
        # A 持有主单，等 B 确实被阻塞后再插入，触发退款外键检查。
        while not blocked:
            result = await t.ledger.refunds.read_from_primary(waiting)
            blocked.extend(result.scalars())
            if not blocked:
                await asyncio.sleep(0.01)
        return await insert(row)

    async def replay():
        await before_insert.wait()
        with t.db.scope(account_id="201"):
            async with t.db.transaction():
                return await t.order_api.lock_business("TRADE", BIZ)

    monkeypatch.setattr(t.ledger.refunds, "insert", insert_after_wait)
    result, original = await race(t, refund(t, order), replay())
    assert blocked == ["pay_app"]
    assert original.order_id == order.order_id == result.order_id
    assert result.state == "SUCCESS" and len(t.channel.refunds) == 1


@pytest.mark.parametrize("trade", ["mysql"], indirect=True)
@pytest.mark.parametrize("kind", ["orders", "refunds"])
async def test_cross_app_first_inserts_on_empty_index(dual, monkeypatch, kind):
    t = dual
    if kind == "orders":
        bind_concurrent_accounts(t, monkeypatch)

        async def purchase():
            with t.db.scope(account_id="201"):
                async with t.db.transaction():
                    assert await t.order_api.lock_business("TRADE", BIZ) is None
                    return await t.order_api.create_order(
                        "TRADE", BIZ, 201, "商城订单" + BIZ, 12345, "CNY"
                    )

        mapper = t.ledger.orders
        demo = t.demo.create(t.create.model_copy(update={"member_id": 202}))
        other = purchase()
    else:
        body = await t.paid()
        order = await paid(t)
        mapper = t.ledger.refunds
        demo = t.demo.refund(body)
        other = refund(t, order)
    assert await t.count(kind) == [0]
    insert = mapper.insert
    barrier = asyncio.Barrier(2)
    connections = set()

    async def together(row):
        # 两笔事务都已查空，分别持有自己的父行锁，同时向空表写入。
        result = await mapper.read_from_primary(select(func.connection_id()))
        connections.add(result.scalar_one())
        await barrier.wait()
        return await insert(row)

    monkeypatch.setattr(mapper, "insert", together)
    first, second = await race(t, demo, other)
    assert len(connections) == 2 and await t.count(kind) == [2]
    if kind == "orders":
        assert int(first.pay_order_id) != second.order_id
        assert second.app_code == "TRADE" and second.member_id == 201
    else:
        assert first.state == second.state == "SUCCESS"
        assert len(t.channel.refunds) == 2


async def test_refund_unique_collision_rechecks_only_original_app(dual, monkeypatch):
    t = dual
    body = await t.paid()
    await t.demo.refund(body)
    await t.dispatch()
    order = await paid(t)
    original = t.channel.refunds[0]
    insert = t.ledger.refunds.insert

    async def collide(row):
        # 两个应用有相同的业务退款号，商户退款号碰撞不能误认另一个应用的结果。
        row.out_refund_no = original.out_refund_no
        return await insert(row)

    monkeypatch.setattr(t.ledger.refunds, "insert", collide)
    with pytest.raises(DatabaseException) as exc:
        await refund(t, order)
    assert exc.value.error_code == DatabaseErrorCodes.UNIQUE_VIOLATION
    assert exc.value.outcome == TransactionOutcome.ROLLED_BACK
    assert await t.refund_api.get_by_business("TRADE", KEY) is None
    assert await t.order_api.get_order("TRADE", order.order_id, False) == order
    assert t.channel.refunds == [original]
