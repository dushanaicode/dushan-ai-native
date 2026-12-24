from datetime import datetime, timedelta

import pytest
import pytest_asyncio
from sqlalchemy.ext.asyncio import create_async_engine
from sqlalchemy.schema import sort_tables

from fixtures.config_factory import ConfigFactory
from fixtures.database_fixtures import owned_tables
from framework.common.page import PageQuery, PageSettings
from framework.starter_database.exception.transaction_outcome import TransactionOutcome
from framework.starter_database.pagination.sql_paginator import SqlPaginator
from framework.starter_database.public import BaseDO, DatabaseSettings, SessionProvider
from module_pay.dal.mapper.pay_app_mapper import PayAppMapper
from module_pay.dal.mapper.pay_attempt_mapper import PayAttemptMapper
from module_pay.dal.mapper.pay_channel_mapper import PayChannelMapper
from module_pay.dal.mapper.pay_demo_order_mapper import PayDemoOrderMapper
from module_pay.dal.mapper.pay_notice_log_mapper import PayNoticeLogMapper
from module_pay.dal.mapper.pay_notice_mapper import PayNoticeMapper
from module_pay.dal.mapper.pay_order_mapper import PayOrderMapper
from module_pay.dal.mapper.pay_receipt_mapper import PayReceiptMapper
from module_pay.dal.mapper.pay_refund_mapper import PayRefundMapper

pytestmark = pytest.mark.unit
NOW = datetime(2026, 12, 20, 11)
END = NOW + timedelta(minutes=15)


@pytest_asyncio.fixture
async def ledger(tmp_path):
    url = f"sqlite+aiosqlite:///{(tmp_path / 'pay.db').as_posix()}"
    tables = sort_tables([t for t in BaseDO.metadata.tables.values() if t.name.startswith("pay_")])
    assert len(tables) == 9
    cfg = ConfigFactory.values()["config"]["models"]["database"]
    cfg.update(
        enabled=True,
        health_check_enabled=False,
        id_strategy="snowflake",
        snowflake_machine_id=671,
        sources=[dict(name="primary", role="primary", weight=100, pool=None, tls=None, url=url)],
    )
    async with (
        owned_tables(create_async_engine(url), tables=tables),
        SessionProvider(DatabaseSettings.model_validate(cfg)).lifespan() as db,
    ):
        mappers = [
            PayAppMapper(),
            PayChannelMapper(),
            PayOrderMapper(),
            PayAttemptMapper(),
            PayReceiptMapper(),
            PayRefundMapper(),
            PayNoticeMapper(),
            PayNoticeLogMapper(),
            PayDemoOrderMapper(),
        ]
        for mapper in mappers:
            mapper.session_provider = db
        mappers[2].paginator = SqlPaginator(ConfigFactory.build(PageSettings, "page"))
        with db.scope(account_id="321"):
            yield db, mappers


async def test_order_owner_binding_version_and_business_keys(ledger):
    db, (apps, channels, orders, attempts, receipts, refunds, notices, logs, demos) = ledger
    async with db.transaction():
        app = await apps.insert(apps.model(app_code="DEMO", name="Demo", status=0))
        channel = await channels.insert(
            channels.model(
                app_id=app.id,
                product="MOCK",
                merchant_no="MOCK",
                gateway_app_id="MOCK",
                credential_ref="TEST",
                status=1,
            )
        )
        order = await orders.insert(
            orders.model(
                app_id=app.id,
                biz_no="A" * 32,
                member_id=10,
                subject="Demo",
                amount_fen=1,
                currency="CNY",
                state="OPEN",
                expires_at=END,
            )
        )
        attempt = await attempts.insert(
            attempts.model(
                order_id=order.id,
                seq_no=1,
                channel_id=channel.id,
                request_key="B" * 32,
                out_trade_no="ORDER123",
                state="WAITING",
                expires_at=END,
            )
        )
        receipt = await receipts.insert(
            receipts.model(
                attempt_id=attempt.id,
                provider="MOCK",
                merchant_no="MOCK",
                trade_no="TRADE123",
                amount_fen=1,
                currency="CNY",
                paid_at=NOW,
                disposition="APPLIED",
            )
        )
        refund = await refunds.insert(
            refunds.model(
                app_id=app.id,
                receipt_id=receipt.id,
                biz_refund_no="C" * 32,
                out_refund_no="R123",
                amount_fen=1,
                reason_code="ORDER_ERROR",
                state="PREPARED",
            )
        )
        demo = await demos.insert(
            demos.model(pay_order_id=order.id, member_id=10, title="Demo", amount_fen=1)
        )
        notice = await notices.insert(
            notices.model(
                event_no="E123",
                order_id=order.id,
                refund_id=None,
                event_type="PAID",
                state="PENDING",
                next_at=NOW,
            )
        )
        log = await logs.insert(logs.model(notice_id=notice.id, attempt_no=1, started_at=NOW))
    assert (await apps.by_code("DEMO")).id == app.id
    assert await apps.update_status(app.id, 1, 1)
    assert not await apps.update_status(app.id, 1, 0)
    assert not await channels.rotate(
        channel.id, 1, merchant_no="OTHER", gateway_app_id="MOCK", credential_ref="NEXT"
    )
    assert (await channels.by_product(app.id, "MOCK")).credential_ref == "TEST"
    assert (await orders.by_business(app.id, "A" * 32)).version == 1
    assert await orders.by_member(order.id, 11) is None
    assert await refunds.by_member(refund.id, 11) is None
    assert (await refunds.by_member(refund.id, 10)).id == refund.id
    assert (await orders.open_page(11, PageQuery())).items == []
    assert (await orders.open_page(10, PageQuery())).items[0].id == order.id
    assert (await attempts.by_request(order.id, "B" * 32)).id == (
        await attempts.by_out_trade_no("ORDER123")
    ).id
    assert (await receipts.by_trade("MOCK", "MOCK", "TRADE123")).id == receipt.id
    assert (
        (await refunds.by_receipt(receipt.id)).id
        == (await refunds.by_business(app.id, "C" * 32)).id
        == (await refunds.by_out_refund_no("R123")).id
    )
    assert (await demos.by_order(order.id)).id == demo.id
    assert (await notices.by_event("E123")).id == (
        await notices.by_order_event(order.id, "PAID")
    ).id
    assert (await logs.by_attempt(notice.id, 1)).id == log.id
    with pytest.raises(RuntimeError, match="transaction_required"):
        await orders.by_id(order.id, lock=True)
    async with db.transaction():
        assert (await orders.by_member(order.id, 10, lock=True)).id == order.id
        assert await orders.transition(
            order.id, 1, "OPEN", {"state": "PAID", "paid_seq": 1, "paid_at": NOW}
        )
        assert not await orders.transition(order.id, 1, "OPEN", {"state": "CLOSED"})
        assert (await orders.by_id(order.id)).state == "PAID"
    assert not await demos.mark_refunded(order.id, 1)
    with pytest.raises(RuntimeError, match="rollback"):
        async with db.transaction():
            assert await demos.mark_paid(order.id, 1)
            assert await logs.finish(log.id, NOW, TransactionOutcome.COMMITTED, None)
            raise RuntimeError("rollback")
    assert not (await demos.by_order(order.id)).paid
    assert (await logs.by_id(log.id)).finished_at is None
    assert await demos.mark_paid(order.id, 1)
    assert not await demos.mark_paid(order.id, 2)
    assert await demos.mark_refunded(order.id, 2)
    assert not await demos.mark_refunded(order.id, 3)
    updated = await demos.by_order(order.id)
    assert (updated.paid, updated.refunded, updated.version) == (True, True, 3)
    assert await logs.finish(log.id, NOW, TransactionOutcome.COMMITTED, None)
    assert not await logs.finish(log.id, NOW, TransactionOutcome.UNKNOWN, None)
    assert (await logs.by_id(log.id)).outcome == "committed"


async def test_due_lease_takeover_rejects_late_writer(ledger):
    _, (apps, _, orders, _, _, _, notices, _, _) = ledger
    # 本地离线库按实际外键顺序建立本次事件。
    app = await apps.insert(apps.model(app_code="DEMO", name="Demo", status=0))
    order = await orders.insert(
        orders.model(
            app_id=app.id,
            biz_no="A" * 32,
            member_id=10,
            subject="Demo",
            amount_fen=1,
            currency="CNY",
            state="OPEN",
            expires_at=END,
        )
    )
    notice = await notices.insert(
        notices.model(
            event_no="E1", order_id=order.id, event_type="PAID", state="PENDING", next_at=NOW
        )
    )
    assert [row.id for row in await notices.due(NOW, 1)] == [notice.id]
    assert await notices.claim(notice.id, 1, "PENDING", token="A", now=NOW, until=END)
    assert not await notices.claim(notice.id, 1, "PENDING", token="B", now=NOW, until=END)
    assert await notices.due(NOW, 1) == []
    assert not await notices.transition(
        notice.id, 2, "RUNNING", {"state": "DONE"}, token="A", now=END
    )
    assert await notices.claim(
        notice.id, 2, "RUNNING", token="B", now=END, until=END + timedelta(minutes=1)
    )
    current = await notices.by_id(notice.id)
    assert (current.state, current.attempts, current.version) == ("UNKNOWN", 2, 3)
    assert not await notices.transition(
        notice.id, 3, "UNKNOWN", {"state": "DONE"}, token="A", now=END
    )
    assert await notices.transition(
        notice.id, 3, "UNKNOWN", {"state": "DONE", "done_at": END}, token="B", now=END
    )
    assert await notices.due(END, 1) == []
