"""发布 SQL、真实登录和 Redis 模拟渠道，直接核对四方落库结果。"""

import asyncio
import base64
from contextlib import AsyncExitStack, asynccontextmanager
from contextvars import Context
from datetime import timedelta
from uuid import uuid4

import pytest
import pytest_asyncio
from httpx import ASGITransport, AsyncClient

from framework.common.exception import GlobalErrorCodeConstants, ServiceException
from framework.starter_database.exception.transaction_outcome import TransactionOutcome
from framework.starter_database.public import DatabaseException, SessionProvider
from framework.starter_job.public import JobResultUnknown
from framework.starter_security.public import SecurityErrorCodes
from module_pay.api.refund.pay_refund_api_impl import PayRefundApiImpl
from module_pay.channel.mock.mock_channel import MockChannel
from module_pay.dal.mapper.pay_notice_mapper import PayNoticeMapper
from module_pay.definitions.constants.error_code_constants import ErrorCodeConstants as PayErrors
from module_pay.service.pay_notice_service import PayNoticeService
from module_pay.service.pay_order_service import PayOrderService
from module_pay.service.pay_refund_service import PayRefundService
from module_product.api.stock.product_stock_api_impl import ProductStockApiImpl
from module_system.api.auth.workload_api import WorkloadApi
from module_trade.dal.mapper.trade_order_log_mapper import TradeOrderLogMapper
from module_trade.definitions.constants.error_code_constants import ErrorCodeConstants as Errors
from module_trade.job.trade_order_job import (
    TradeJobParameters,
    TradeOrderReceiveJob,
    TradeOrderReconcileJob,
)
from module_trade.spi.notice.trade_notice_provider import TradeNoticeProvider
from module_trade.util.trade_transition_utils import now_utc

pytestmark = pytest.mark.asyncio(loop_scope="module")
MEMBER = "/app-api/trade/"
ADMIN = "/admin-api/trade/"
PAY = "/admin-api/pay/"
APPLICATION = "10800000020001"
RECEIVER = dict(name="测试", mobile="13910000001", fullAddress="测试地址")
IMAGE = base64.b64decode(
    "iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAQAAAC1HAwCAAAAC0lEQVR42mP8/x8AAwMCAO+jRZkAAAAASUVORK5CYII="
)


def key():
    return uuid4().hex.upper()


def result(response, code=0):
    __tracebackhide__ = True
    assert response.status_code == 200, response.status_code
    payload = response.json()
    assert payload["code"] == code, (response.request.url.path, payload["code"], code)
    if "/trade/" in response.request.url.path and code == 0:
        assert response.headers["cache-control"] == "no-store"
    return payload["data"]


def action(detail):
    return dict(id=detail["id"], version=detail["version"])


def approval(detail):
    return dict(
        id=detail["id"],
        orderVersion=detail["orderVersion"],
        refundVersion=detail["refundVersion"],
        payVersion=detail["payVersion"],
    )


class Shop:
    def __init__(self, app, db):
        self.ctx = app.state.application_context
        self.db = db

    def sql(self, statement, args=()):
        with self.db.cursor() as cursor:
            cursor.execute(statement, args)
            return cursor.fetchall()

    async def run(self, capability):
        with self.ctx.execution():
            container = self.ctx.container
            async with container.get(WorkloadApi).scope(capability):
                if capability == "pay.notice.dispatch":
                    return await container.get(PayNoticeService).sweep()
                if capability == "pay.order.sync":
                    return await container.get(PayOrderService).sweep()
                if capability == "pay.refund.sync":
                    return await container.get(PayRefundService).sweep()
                job = {
                    "trade.order.receive": TradeOrderReceiveJob,
                    "trade.order.reconcile": TradeOrderReconcileJob,
                }[capability]
                return await container.get(job).execute(TradeJobParameters(), None)

    async def purchase(self, mode="EXPRESS"):
        sku = dict(
            id=None,
            specs=[],
            priceFen=1599,
            marketPriceFen=None,
            costPriceFen=None,
            stock=1,
            barcode=None,
            imageUrl=None,
        )
        spu = dict(
            name=key(),
            categoryId=self.category,
            fulfillmentType=mode,
            brandId=None,
            description=None,
            sort=0,
            imageUrls=[self.image],
            skus=[sku],
        )
        identifier = result(await self.admin.post("/admin-api/product/spu/create", json=spu))
        result(
            await self.admin.put(
                "/admin-api/product/spu/update-status",
                json=dict(id=identifier, version=1, status=1),
            )
        )
        detail = result(
            await self.member.get("/app-api/product/spu/get", params=dict(id=identifier))
        )
        return dict(
            requestKey=key(),
            spuId=identifier,
            skuId=detail["skus"][0]["id"],
            spuVersion=detail["spuVersion"],
            quantity=1,
            expectedUnitPriceFen=1599,
            fulfillmentType=mode,
            deliveryTarget="user@example.invalid" if mode == "MANUAL" else None,
            receiver=RECEIVER if mode == "EXPRESS" else None,
        )

    async def create(self, mode="EXPRESS"):
        req = await self.purchase(mode)
        order = result(await self.member.post(MEMBER + "order/create", json=req))
        assert order["amountFen"] == 1599 and order["orderNo"] == req["requestKey"]
        return order

    async def detail(self, order):
        return result(await self.member.get(MEMBER + "order/get", params=dict(id=order["id"])))

    async def submit(self, order):
        req = dict(orderId=order["payOrderId"], version=1, product="MOCK", requestKey=key())
        attempt = result(await self.member.post("/app-api/pay/order/submit", json=req))
        return dict(
            id=order["payOrderId"], version=attempt["version"], attemptId=attempt["attemptId"]
        )

    async def paid(self, mode="EXPRESS"):
        order = await self.create(mode)
        mark = await self.submit(order)
        result(await self.admin.post(PAY + "order/mock-pay", json=mark))
        await self.run("pay.notice.dispatch")
        self.check(order, "PAID", (1, 1), "TO_FULFILL", "CREATE PAID")
        return await self.detail(order)

    def check(self, order, payment, stock, state, events):
        (fact,) = self.sql(
            """SELECT s.stock,s.reserved_stock,o.state,o.version,p.state,o.amount_fen,p.amount_fen,p.biz_no,o.order_no
            FROM trade_order o JOIN product_sku s ON s.id=o.sku_id JOIN pay_order p ON p.id=o.pay_order_id WHERE o.id=%s""",
            (order["id"],),
        )
        assert fact == (
            *stock,
            state,
            len(events.split()),
            payment,
            1599,
            1599,
            order["orderNo"],
            order["orderNo"],
        )
        logs = self.sql(
            "SELECT order_version,action FROM trade_order_log WHERE order_id=%s ORDER BY order_version",
            (order["id"],),
        )
        assert logs == tuple(enumerate(events.split(), 1))

    async def apply(self, order):
        req = dict(
            orderId=order["id"], version=order["version"], applyKey=key(), reason="申请整单退款"
        )
        applied = result(await self.member.post(MEMBER + "refund/apply", json=req))
        assert result(await self.member.post(MEMBER + "refund/apply", json=req)) == applied
        return await self.refund(applied)

    async def refund(self, record):
        return result(await self.admin.get(ADMIN + "refund/get", params=dict(id=record["id"])))

    async def approve(self, record, code=0):
        req = dict(
            **approval(record),
            decision="APPROVE",
            reviewNote="仅限内部",
            reasonCode="CUSTOMER_REQUEST",
            evidenceRef=None if record["orderState"] == "TO_FULFILL" else "RECEIVED",
        )
        return result(await self.admin.post(ADMIN + "refund/review", json=req), code)


@pytest_asyncio.fixture(scope="module", loop_scope="module")
async def shop(trade_app, trade_database):
    __tracebackhide__ = True
    app, password = trade_app
    shop = Shop(app, trade_database[0][2])
    async with AsyncExitStack() as stack:

        async def login(domain, identity):
            __tracebackhide__ = True
            client = await stack.enter_async_context(
                AsyncClient(transport=ASGITransport(app=app), base_url="http://testserver")
            )
            if domain == "admin":
                data = result(
                    await client.post(
                        "/admin-api/system/auth/login",
                        json=dict(username=identity, password=password),
                    )
                )
            else:
                data = result(
                    await client.post(
                        "/app-api/member/auth/login", json=dict(mobile=identity, password=password)
                    )
                )
            client.headers.update({"Authorization": "Bearer " + data["accessToken"]})
            return client

        shop.admin = await login("admin", "admin")
        shop.other = await login("admin", "dushan")
        shop.member = await login("member", "13910000001")
        shop.stranger = await login("member", "13910000002")
        channel = result(
            await shop.admin.post(
                PAY + "channel/create",
                json=dict(appId=APPLICATION, product="MOCK", credentialRef="LOCAL_MOCK"),
            )
        )
        for typ, ident in (("channel", channel["id"]), ("app", APPLICATION)):
            result(
                await shop.admin.put(
                    PAY + typ + "/update-status", json=dict(id=ident, version=1, status=1)
                )
            )
        shop.image = result(
            await shop.admin.post(
                "/admin-api/infra/file/business-upload",
                data={"usage": "public-image"},
                files={"file": (key() + ".png", IMAGE, "image/png")},
            )
        )
        shop.category = "0"
        for _ in range(2):
            shop.category = result(
                await shop.admin.post(
                    "/admin-api/product/category/create",
                    json=dict(parentId=shop.category, name=key(), imageUrl=None, status=1, sort=0),
                )
            )
        yield shop


async def test_ship_shorten_receive_approve_and_refund(shop):
    order = await shop.paid()
    claim = result(await shop.admin.post(ADMIN + "order/claim", json=action(order)))
    assert claim["receiver"] == RECEIVER and claim["canShip"]
    ship = dict(**action(claim), carrier="测试快递", trackingNo=key())
    shipped = result(await shop.admin.post(ADMIN + "order/ship", json=ship))
    assert result(await shop.admin.post(ADMIN + "order/ship", json=ship)) == shipped
    assert shipped["receiver"] is None
    shop.check(order, "PAID", (0, 0), "SHIPPED", "CREATE PAID CLAIM SHIP")
    shop.sql(
        "UPDATE trade_order SET shipped_at=UTC_TIMESTAMP()-INTERVAL 2 DAY,auto_receive_at=UTC_TIMESTAMP()+INTERVAL 12 DAY,next_check_at=UTC_TIMESTAMP()+INTERVAL 12 DAY WHERE id=%s",
        (order["id"],),
    )
    assert await shop.run("trade.order.receive") == "已检查 0 条 / Checked 0 records"
    shop.sql("UPDATE infra_config_data SET value='1' WHERE id=10800000030001")
    await asyncio.gather(shop.run("trade.order.receive"), shop.run("trade.order.receive"))
    shop.sql("UPDATE infra_config_data SET value='14' WHERE id=10800000030001")
    shop.check(order, "PAID", (0, 0), "COMPLETED", "CREATE PAID CLAIM SHIP AUTO_RECEIVE")
    record = await shop.apply(await shop.detail(order))
    reviewed = await shop.approve(record)
    assert reviewed["payRefundState"] == "SUCCESS"
    await shop.run("pay.notice.dispatch")
    shop.check(
        order,
        "REFUNDED",
        (0, 0),
        "REFUNDED",
        "CREATE PAID CLAIM SHIP AUTO_RECEIVE APPLY APPROVE REFUNDED",
    )
    detail = await shop.detail(order)
    assert detail["refunds"][0]["state"] == "SUCCESS" and detail["refunds"][0]["reviewNote"] is None
    assert "仅限内部" not in str(detail)


@pytest.mark.parametrize("mode", ["MANUAL", "EXPRESS"])
async def test_handover_uses_recorded_delivery_and_version(shop, mode):
    order = await shop.paid(mode)
    claim = result(await shop.admin.post(ADMIN + "order/claim", json=action(order)))
    release = dict(**action(claim), reason="本人解除")
    own_release = result(await shop.admin.post(ADMIN + "order/release", json=release))
    assert own_release["state"] == "TO_FULFILL" and own_release["claimedBy"] is None
    claim = result(await shop.admin.post(ADMIN + "order/claim", json=action(own_release)))
    result(
        await shop.admin.post(ADMIN + "order/release", json=release), Errors.VERSION_CONFLICT.code
    )
    assert (await shop.other.post(ADMIN + "order/release", json=action(claim))).json()[
        "code"
    ] == 422
    handover = await shop.other.post(
        ADMIN + "order/release", json=dict(**action(claim), reason="接替原办理人")
    )
    new = result(handover)
    assert handover.json()["message"] == "请先与原办理人确认没有寄出"
    again = await shop.other.post(
        ADMIN + "order/release", json=dict(**action(claim), reason="接替原办理人")
    )
    assert result(again) == new and again.json()["message"] == handover.json()["message"]
    assert new["claimedBy"] != claim["claimedBy"] and new["version"] == claim["version"] + 2
    assert [log["action"] for log in new["timeline"][-2:]] == ["RELEASE", "CLAIM"]
    assert new["timeline"][-2]["reason"] == "接替原办理人"
    old = result(await shop.admin.get(ADMIN + "order/get", params=dict(id=order["id"])))
    assert old["receiver"] is None and old["deliveryTarget"] is None
    if mode == "MANUAL":
        path = ADMIN + "order/complete"
        proof = dict(deliveryRef=key(), deliveryNote="已开通")
        state, event = "COMPLETED", "COMPLETE"
    else:
        path = ADMIN + "order/ship"
        proof = dict(carrier="测试快递", trackingNo=key())
        state, event = "SHIPPED", "SHIP"
    result(await shop.admin.post(path, json=action(claim) | proof), Errors.VERSION_CONFLICT.code)
    result(await shop.admin.post(path, json=action(new) | proof), Errors.CLAIM_CONFLICT.code)
    delivered = result(await shop.other.post(path, json=action(new) | proof))
    assert not delivered["canRelease"]
    result(
        await shop.admin.post(
            ADMIN + "order/release", json=dict(**action(delivered), reason="不允许再次办理")
        ),
        Errors.ORDER_STATE_INVALID.code,
    )
    events = "CREATE PAID CLAIM RELEASE CLAIM RELEASE CLAIM " + event
    shop.check(order, "PAID", (0, 0), state, events)
    if mode == "EXPRESS":
        result(await shop.member.post(MEMBER + "order/receive", json=action(delivered)))
        shop.check(order, "PAID", (0, 0), "COMPLETED", events + " RECEIVE")


async def test_last_unit_global_key_ownership_and_no_client_amount(shop):
    request = await shop.purchase()
    create = MEMBER + "order/create"
    result(await shop.member.post(create, json=request | {"amountFen": 1}), 422)
    result(
        await shop.member.post(create, json=request | {"expectedUnitPriceFen": 1}),
        Errors.PRODUCT_UNAVAILABLE.code,
    )
    responses = await asyncio.gather(*(shop.member.post(create, json=request) for _ in range(2)))
    original, replay = map(result, responses)
    assert original == replay
    result(await shop.stranger.post(create, json=request), Errors.NOT_FOUND.code)
    result(await shop.member.post(create, json=request | {"quantity": 2}), Errors.KEY_CONFLICT.code)
    result(
        await shop.stranger.get(MEMBER + "order/get", params={"id": original["id"]}),
        Errors.NOT_FOUND.code,
    )
    cancel = dict(**action(original), payVersion=1)
    result(await shop.stranger.post(MEMBER + "order/cancel", json=cancel), Errors.NOT_FOUND.code)
    result(
        await shop.stranger.post(MEMBER + "order/receive", json=action(original)),
        Errors.NOT_FOUND.code,
    )
    result(
        await shop.stranger.post(
            MEMBER + "refund/apply",
            json=dict(orderId=original["id"], version=1, applyKey=key(), reason="测试"),
        ),
        Errors.NOT_FOUND.code,
    )
    denied = await shop.other.post(ADMIN + "order/cancel", json=cancel)
    assert denied.json()["code"] == SecurityErrorCodes.DENIED.code
    shop.check(original, "OPEN", (1, 1), "WAIT_PAY", "CREATE")
    result(await shop.member.post(MEMBER + "order/cancel", json=cancel))
    shop.check(original, "CLOSED", (1, 0), "CANCELLED", "CREATE CANCEL")
    request = await shop.purchase()
    responses = await asyncio.gather(
        *(shop.member.post(create, json=request | {"requestKey": key()}) for _ in range(2))
    )
    assert sorted(r.json()["code"] for r in responses) == [0, Errors.PRODUCT_UNAVAILABLE.code]
    winner = next(result(r) for r in responses if r.json()["code"] == 0)
    shop.check(winner, "OPEN", (1, 1), "WAIT_PAY", "CREATE")
    result(await shop.admin.post(ADMIN + "order/cancel", json=dict(**action(winner), payVersion=1)))
    shop.check(winner, "CLOSED", (1, 0), "CANCELLED", "CREATE CANCEL")


async def test_close_requires_payment_confirmation_and_reentry(shop):
    order = await shop.create()
    await shop.run("pay.order.sync")
    shop.check(order, "OPEN", (1, 1), "WAIT_PAY", "CREATE")
    shop.sql(
        "UPDATE pay_order SET expires_at=UTC_TIMESTAMP()-INTERVAL 1 MINUTE WHERE id=%s",
        (order["payOrderId"],),
    )
    shop.sql(
        "UPDATE trade_order o JOIN pay_order p ON p.id=o.pay_order_id SET o.expires_at=p.expires_at,o.next_check_at=p.expires_at WHERE o.id=%s",
        (order["id"],),
    )
    await shop.run("trade.order.reconcile")
    shop.check(order, "OPEN", (1, 1), "WAIT_PAY", "CREATE")
    await shop.run("pay.order.sync")
    shop.check(order, "CLOSED", (1, 1), "WAIT_PAY", "CREATE")
    shop.sql(
        "UPDATE trade_order SET next_check_at=UTC_TIMESTAMP()-INTERVAL 1 MINUTE WHERE id=%s",
        (order["id"],),
    )
    await asyncio.gather(shop.run("trade.order.reconcile"), shop.run("trade.order.reconcile"))
    shop.check(order, "CLOSED", (1, 0), "CANCELLED", "CREATE CANCEL")


async def test_cancel_racing_payment_and_duplicate_dispatch(shop):
    order = await shop.create()
    mark = await shop.submit(order)
    cancel = dict(**action(order), payVersion=mark["version"])
    closing, paid = await asyncio.gather(
        shop.member.post(MEMBER + "order/cancel", json=cancel),
        shop.admin.post(PAY + "order/mock-pay", json=mark),
    )
    assert 0 in (closing.json()["code"], paid.json()["code"])
    await asyncio.gather(shop.run("pay.notice.dispatch"), shop.run("pay.notice.dispatch"))
    shop.sql(
        "UPDATE trade_order SET next_check_at=UTC_TIMESTAMP()-INTERVAL 1 MINUTE WHERE id=%s AND state='WAIT_PAY'",
        (order["id"],),
    )
    await shop.run("trade.order.reconcile")
    detail = await shop.detail(order)
    if detail["payState"] == "PAID":
        shop.check(order, "PAID", (1, 1), "TO_FULFILL", "CREATE PAID")
    else:
        shop.check(order, "CLOSED", (1, 0), "CANCELLED", "CREATE CANCEL")


async def test_claim_and_application_serialize_and_rejection_unfreezes(shop):
    order = await shop.paid()
    claim, apply = await asyncio.gather(
        shop.admin.post(ADMIN + "order/claim", json=action(order)),
        shop.member.post(
            MEMBER + "refund/apply",
            json=dict(orderId=order["id"], version=2, applyKey=key(), reason="申请退款"),
        ),
    )
    assert sorted([claim.json()["code"], apply.json()["code"]]) == [0, Errors.VERSION_CONFLICT.code]
    events = "CREATE PAID"
    if claim.json()["code"] == 0:
        shop.check(order, "PAID", (1, 1), "FULFILLING", events + " CLAIM")
        released = result(
            await shop.admin.post(
                ADMIN + "order/release", json=dict(**action(result(claim)), reason="本人解除")
            )
        )
        record = await shop.apply(released)
        events += " CLAIM RELEASE"
    else:
        record = await shop.refund(result(apply))
    shop.check(order, "PAID", (1, 1), "TO_FULFILL", events + " APPLY")
    req = dict(
        id=record["id"],
        orderVersion=record["orderVersion"],
        refundVersion=record["refundVersion"],
        decision="REJECT",
        reviewNote="驳回理由",
    )
    result(await shop.admin.post(ADMIN + "refund/review", json=req))
    details = await shop.detail(order)
    assert details["refunds"][0]["reviewNote"] == "驳回理由"
    result(await shop.admin.post(ADMIN + "order/claim", json=action(details)))
    shop.check(order, "PAID", (1, 1), "FULFILLING", events + " APPLY REJECT CLAIM")


@pytest.mark.parametrize("decision", ["REJECT", "APPROVE"])
async def test_latest_application_follows_order_versions_despite_reversed_clocks(shop, decision):
    order = await shop.paid()
    first = await shop.apply(order)

    async def reject(row, reason):
        req = dict(
            id=row["id"],
            orderVersion=row["orderVersion"],
            refundVersion=row["refundVersion"],
            decision="REJECT",
            reviewNote=reason,
        )
        result(await shop.admin.post(ADMIN + "refund/review", json=req))

    await reject(first, "第一次驳回")
    second = await shop.apply(await shop.detail(order))
    shop.sql(
        "UPDATE trade_refund SET create_time=create_time-INTERVAL 1 DAY WHERE id=%s",
        (second["id"],),
    )
    assert shop.sql(
        "SELECT id FROM trade_refund WHERE order_id=%s ORDER BY create_time DESC", (order["id"],)
    ) == ((int(first["id"]),), (int(second["id"]),))
    detail = await shop.detail(order)
    assert [item["id"] for item in detail["refunds"]] == [second["id"], first["id"]]
    assert detail["refundState"] == "REQUESTED" and not detail["canApplyRefund"]
    for client, base in [(shop.admin, ADMIN), (shop.member, MEMBER)]:
        page = result(
            await client.get(
                base + "order/page", params=dict(page=1, pageSize=10, orderNo=order["orderNo"])
            )
        )
        assert [item["refundState"] for item in page["items"]] == ["REQUESTED"]
    current = result(await shop.admin.get(ADMIN + "order/get", params=dict(id=order["id"])))
    assert current["refundState"] == "REQUESTED" and not current["canClaim"]
    result(
        await shop.admin.post(ADMIN + "order/claim", json=action(current)),
        Errors.REFUND_ACTIVE.code,
    )
    events = "CREATE PAID APPLY REJECT APPLY"
    shop.check(order, "PAID", (1, 1), "TO_FULFILL", events)
    if decision == "REJECT":
        await reject(second, "第二次驳回")
        detail = await shop.detail(order)
        assert [item["reviewNote"] for item in detail["refunds"]] == ["第二次驳回", "第一次驳回"]
        result(await shop.admin.post(ADMIN + "order/claim", json=action(detail)))
        shop.check(order, "PAID", (1, 1), "FULFILLING", events + " REJECT CLAIM")
    else:
        await shop.approve(second)
        await shop.run("pay.notice.dispatch")
        assert (await shop.detail(order))["refundState"] == "SUCCESS"
        shop.check(order, "REFUNDED", (1, 0), "REFUNDED", events + " APPROVE REFUNDED")


@pytest.mark.parametrize("interruption", ["before", "after", "notice_first"])
async def test_approval_interruption_never_reissues_unknown_and_handles_notice_first(
    shop, monkeypatch, interruption
):
    order = await shop.paid()
    record = await shop.apply(order)
    original = PayRefundApiImpl.create_refund
    calls = []

    async def interrupted(api, *args, **kwargs):
        calls.append(args[2])
        shop.check(order, "PAID", (1, 1), "TO_FULFILL", "CREATE PAID APPLY APPROVE")
        if interruption == "before" and len(calls) == 1:
            raise ServiceException(Errors.RESULT_UNKNOWN)
        reply = await original(api, *args, **kwargs)
        if interruption == "after":
            raise ServiceException(Errors.RESULT_UNKNOWN)
        # 模拟独立派发进程先于出款回包提交。
        await asyncio.create_task(shop.run("pay.notice.dispatch"), context=Context())
        return reply

    with monkeypatch.context() as patch:
        patch.setattr(PayRefundApiImpl, "create_refund", interrupted)
        if interruption == "notice_first":
            response = await shop.approve(record)
            assert response["state"] == "SUCCESS"
        else:
            await shop.approve(record, code=Errors.RESULT_UNKNOWN.code)
            approved = await shop.refund(record)
            assert approved["state"] == "APPROVED"
            if interruption == "before":
                assert approved["canResume"] and not approved["canRetry"]
                assert (
                    shop.sql(
                        "SELECT id FROM pay_refund WHERE biz_refund_no=%s", (record["bizRefundNo"],)
                    )
                    == ()
                )
            check = result(await shop.admin.post(ADMIN + "refund/resume", json=approval(approved)))
            assert check["payRefundState"] == "SUCCESS"
            await shop.run("pay.notice.dispatch")
        assert calls == [record["bizRefundNo"]] * (2 if interruption == "before" else 1)
    shop.check(order, "REFUNDED", (1, 0), "REFUNDED", "CREATE PAID APPLY APPROVE REFUNDED")
    assert shop.sql(
        "SELECT state FROM pay_refund WHERE biz_refund_no=%s", (record["bizRefundNo"],)
    ) == (("SUCCESS",),)


@pytest.mark.parametrize("case", ["double_click", "two_admins", "stale", "sending", "notice_first"])
async def test_confirmed_resume_uses_one_original_refund_and_one_channel_send(
    shop, monkeypatch, case
):
    order = await shop.paid()
    record = await shop.apply(order)

    async def interrupted(api, *args):
        raise ServiceException(Errors.RESULT_UNKNOWN)

    with monkeypatch.context() as patch:
        patch.setattr(PayRefundApiImpl, "create_refund", interrupted)
        await shop.approve(record, code=Errors.RESULT_UNKNOWN.code)
    approved = await shop.refund(record)
    req = approval(approved)
    assert approved["canResume"] and approved["payRefundId"] is None
    result(
        await shop.admin.post(ADMIN + "refund/retry", json=req | {"payRefundVersion": 1}),
        Errors.RESULT_UNKNOWN.code,
    )
    create = PayRefundApiImpl.create_refund
    refund = MockChannel.refund
    creation = asyncio.Barrier(2)
    sending = asyncio.Event()
    release = asyncio.Event()
    sends = []

    async def enter(api, *args):
        assert args == (
            "TRADE",
            int(order["payOrderId"]),
            record["bizRefundNo"],
            1599,
            "CUSTOMER_REQUEST",
            approved["payVersion"],
        )
        if case in ("double_click", "two_admins"):
            # 两个请求都查空且结束交易事务后，才放行至支付的串行建退。
            await asyncio.wait_for(creation.wait(), 15)
        reply = await create(api, *args)
        if case == "notice_first":
            await asyncio.create_task(shop.run("pay.notice.dispatch"), context=Context())
        return reply

    async def send(channel, request):
        sends.append(request.out_refund_no)
        if case == "sending":
            sending.set()
            await asyncio.wait_for(release.wait(), 15)
        return await refund(channel, request)

    monkeypatch.setattr(PayRefundApiImpl, "create_refund", enter)
    monkeypatch.setattr(MockChannel, "refund", send)
    url = ADMIN + "refund/resume"
    if case == "stale":
        for field in ("orderVersion", "refundVersion", "payVersion"):
            result(
                await shop.admin.post(url, json=req | {field: req[field] - 1}),
                Errors.VERSION_CONFLICT.code,
            )
        shop.sql("UPDATE pay_order SET version=version+1 WHERE id=%s", (order["payOrderId"],))
        refreshed = await shop.refund(record)
        assert not refreshed["canResume"]
        result(await shop.admin.post(url, json=approval(refreshed)), Errors.VERSION_CONFLICT.code)
        assert (
            not sends
            and shop.sql(
                "SELECT id FROM pay_refund WHERE biz_refund_no=%s", (record["bizRefundNo"],)
            )
            == ()
        )
        shop.check(order, "PAID", (1, 1), "TO_FULFILL", "CREATE PAID APPLY APPROVE")
        return
    if case in ("double_click", "two_admins"):
        second = shop.other if case == "two_admins" else shop.admin
        replies = await asyncio.gather(shop.admin.post(url, json=req), second.post(url, json=req))
        assert sorted(reply.json()["code"] for reply in replies) == [
            0,
            PayErrors.KEY_CONFLICT.code if case == "two_admins" else 0,
        ]
    elif case == "sending":
        task = asyncio.create_task(shop.admin.post(url, json=req))
        try:
            await asyncio.wait_for(sending.wait(), 15)
            during = await shop.refund(record)
            assert during["payRefundState"] == "SENDING"
            checked = result(await shop.admin.post(url, json=approval(during)))
            assert checked["payRefundId"] == during["payRefundId"]
        finally:
            release.set()
            result(await task)
    else:
        assert result(await shop.admin.post(url, json=req))["state"] == "SUCCESS"
    await shop.run("pay.notice.dispatch")
    assert len(sends) == 1
    assert shop.sql(
        "SELECT out_refund_no,state,amount_fen,reason_code FROM pay_refund WHERE biz_refund_no=%s",
        (record["bizRefundNo"],),
    ) == ((sends[0], "SUCCESS", 1599, "CUSTOMER_REQUEST"),)
    shop.check(order, "REFUNDED", (1, 0), "REFUNDED", "CREATE PAID APPLY APPROVE REFUNDED")


async def test_retry_only_confirmed_failure_by_original_id(shop, monkeypatch):
    order = await shop.paid()
    record = await shop.apply(order)

    async def failed(channel, request):
        unknown = await channel.query_refund(request)
        return unknown.model_copy(
            update=dict(
                result="REJECTED", verified=frozenset({"MOCK"}), failure="PROVIDER_REJECTED"
            )
        )

    with monkeypatch.context() as patch:
        patch.setattr(MockChannel, "refund", failed)
        approved = await shop.approve(record)
    assert approved["payRefundState"] == "FAILED" and approved["canRetry"]
    shop.check(order, "PAID", (1, 1), "TO_FULFILL", "CREATE PAID APPLY APPROVE")
    attempt = approval(approved) | {"payRefundVersion": approved["payRefundVersion"]}
    result(
        await shop.admin.post(
            ADMIN + "refund/retry",
            json=attempt | {"payRefundVersion": attempt["payRefundVersion"] + 1},
        ),
        Errors.VERSION_CONFLICT.code,
    )
    paid = result(await shop.admin.post(ADMIN + "refund/retry", json=attempt))
    assert paid["payRefundId"] == approved["payRefundId"] and paid["payRefundState"] == "SUCCESS"
    await shop.run("pay.notice.dispatch")
    shop.check(order, "REFUNDED", (1, 0), "REFUNDED", "CREATE PAID APPLY APPROVE REFUNDED")


async def test_unknown_refund_check_never_resends(shop, monkeypatch):
    order = await shop.paid()
    record = await shop.apply(order)
    calls = []

    async def unknown(channel, request):
        calls.append(request.out_refund_no)
        return await channel.query_refund(request)

    with monkeypatch.context() as patch:
        patch.setattr(MockChannel, "refund", unknown)
        approved = await shop.approve(record)
        assert approved["payRefundState"] == "UNKNOWN" and not approved["canRetry"]
        checked = result(await shop.admin.post(ADMIN + "refund/resume", json=approval(approved)))
        assert checked["payRefundState"] == "UNKNOWN"
        req = approval(checked) | {"payRefundVersion": checked["payRefundVersion"]}
        result(
            await shop.admin.post(ADMIN + "refund/retry", json=req),
            Errors.REFUND_STATE_INVALID.code,
        )
        # 数据库与应用进程各自取整到秒，明确放到过去以验证本轮确实查了原号。
        shop.sql(
            "UPDATE pay_refund SET next_check_at=UTC_TIMESTAMP()-INTERVAL 1 MINUTE WHERE id=%s",
            (checked["payRefundId"],),
        )
        checks = "SELECT check_count FROM pay_refund WHERE id=%s"
        args = (checked["payRefundId"],)
        ((count,),) = shop.sql(checks, args)
        await shop.run("pay.refund.sync")
        assert shop.sql(checks, args) == ((count + 1,),)
    assert len(calls) == 1
    assert shop.sql(
        "SELECT state,out_refund_no FROM pay_refund WHERE biz_refund_no=%s",
        (record["bizRefundNo"],),
    ) == (("UNKNOWN", calls[0]),)
    shop.check(order, "REFUNDING", (1, 1), "TO_FULFILL", "CREATE PAID APPLY APPROVE")


async def test_refund_waits_for_paid_notice_then_duplicate_replay(shop, monkeypatch):
    order = await shop.paid()
    record = await shop.apply(order)
    reviewed = await shop.approve(record)
    assert reviewed["payRefundState"] == "SUCCESS"
    # 支付在批准前已核 PAID。模拟首轮退款派发未查到付款通知，不能重复发起或提前解除占用。
    original = PayNoticeMapper.by_order_event

    async def pending(mapper, order_id, event_type, *, lock=False):
        if order_id == int(order["payOrderId"]) and event_type == "PAID":
            return None
        return await original(mapper, order_id, event_type, lock=lock)

    with monkeypatch.context() as patch:
        patch.setattr(PayNoticeMapper, "by_order_event", pending)
        await shop.run("pay.notice.dispatch")
    shop.check(order, "REFUNDED", (1, 1), "TO_FULFILL", "CREATE PAID APPLY APPROVE")
    assert shop.sql(
        "SELECT state FROM pay_notice WHERE order_id=%s AND event_type='REFUNDED'",
        (order["payOrderId"],),
    ) == (("UNKNOWN",),)
    shop.sql(
        "UPDATE pay_notice SET next_at=UTC_TIMESTAMP()-INTERVAL 1 MINUTE WHERE order_id=%s AND event_type='REFUNDED'",
        (order["payOrderId"],),
    )
    await asyncio.gather(shop.run("pay.notice.dispatch"), shop.run("pay.notice.dispatch"))
    shop.check(order, "REFUNDED", (1, 0), "REFUNDED", "CREATE PAID APPLY APPROVE REFUNDED")
    assert shop.sql(
        "SELECT state FROM pay_notice WHERE order_id=%s ORDER BY id", (order["payOrderId"],)
    ) == (("DONE",), ("DONE",))


@pytest.mark.parametrize("event", ["PAID", "REFUNDED"])
async def test_unknown_notice_recovers_original_event_after_lease(shop, monkeypatch, event):
    if event == "PAID":
        order = await shop.create()
        result(await shop.admin.post(PAY + "order/mock-pay", json=await shop.submit(order)))
        before = ("PAID", (1, 1), "WAIT_PAY", "CREATE")
        after = ("PAID", (1, 1), "TO_FULFILL", "CREATE PAID")
    else:
        order = await shop.paid()
        record = await shop.apply(order)
        await shop.approve(record)
        before = ("REFUNDED", (1, 1), "TO_FULFILL", "CREATE PAID APPLY APPROVE")
        after = ("REFUNDED", (1, 0), "REFUNDED", "CREATE PAID APPLY APPROVE REFUNDED")
    with shop.ctx.execution():
        db = shop.ctx.container.get(SessionProvider)
    original = TradeNoticeProvider.handle
    query = "SELECT id,event_no,state FROM pay_notice WHERE order_id=%s AND event_type=%s"
    args = (order["payOrderId"], event)
    ((identifier, number, initial),) = shop.sql(query, args)
    assert initial == "PENDING"

    async def lose_rollback_ack(provider, notice):
        await original(provider, notice)
        async with db.read_session(force_primary=True) as session:
            rollback = session.rollback

            async def lost():
                await rollback()
                raise TimeoutError

            patch.setattr(session, "rollback", lost)
        raise RuntimeError("controlled")

    with monkeypatch.context() as patch:
        patch.setattr(TradeNoticeProvider, "handle", lose_rollback_ack)
        await shop.run("pay.notice.dispatch")
    shop.check(order, *before)
    assert shop.sql(query, args) == ((identifier, number, "UNKNOWN"),)
    assert shop.sql(
        "SELECT next_at>UTC_TIMESTAMP(), lease_token FROM pay_notice WHERE id=%s", (identifier,)
    ) == ((1, None),)
    await shop.run("pay.notice.dispatch")
    assert shop.sql(query, args) == ((identifier, number, "UNKNOWN"),)
    shop.sql(
        "UPDATE pay_notice SET next_at=UTC_TIMESTAMP()-INTERVAL 1 MINUTE WHERE id=%s", (identifier,)
    )
    await shop.run("pay.notice.dispatch")
    assert shop.sql(query, args) == ((identifier, number, "PENDING"),)
    shop.check(order, *before)
    await asyncio.gather(shop.run("pay.notice.dispatch"), shop.run("pay.notice.dispatch"))
    assert shop.sql(query, args) == ((identifier, number, "DONE"),)
    assert shop.sql(
        "SELECT outcome FROM pay_notice_log WHERE notice_id=%s ORDER BY attempt_no", (identifier,)
    ) == (("unknown",), ("not_executed",), ("committed",))
    assert shop.sql(
        "SELECT event_no FROM trade_order_log WHERE order_id=%s AND action=%s", (order["id"], event)
    ) == ((number,),)
    shop.check(order, *after)
    if event == "REFUNDED":
        assert (await shop.refund(record))["state"] == "SUCCESS"
        assert shop.sql(
            "SELECT state FROM pay_refund WHERE biz_refund_no=%s", (record["bizRefundNo"],)
        ) == (("SUCCESS",),)


async def test_lost_order_log_rolls_back_payment_stock_and_order(shop, monkeypatch):
    req = await shop.purchase()

    async def fail_write(mapper, log):
        raise ServiceException(Errors.RESULT_UNKNOWN)

    with monkeypatch.context() as patch:
        patch.setattr(TradeOrderLogMapper, "insert", fail_write)
        result(
            await shop.member.post(MEMBER + "order/create", json=req), Errors.RESULT_UNKNOWN.code
        )
    assert shop.sql(
        "SELECT stock,reserved_stock FROM product_sku WHERE id=%s", (req["skuId"],)
    ) == ((1, 0),)
    assert shop.sql("SELECT id FROM trade_order WHERE order_no=%s", (req["requestKey"],)) == ()
    assert shop.sql("SELECT id FROM pay_order WHERE biz_no=%s", (req["requestKey"],)) == ()
    order = result(await shop.member.post(MEMBER + "order/create", json=req))
    shop.check(order, "OPEN", (1, 1), "WAIT_PAY", "CREATE")
    result(
        await shop.member.post(MEMBER + "order/cancel", json=dict(**action(order), payVersion=1))
    )


async def test_extended_deadline_then_shortening_with_refund_hold(shop):
    order = await shop.paid()
    claim = result(await shop.admin.post(ADMIN + "order/claim", json=action(order)))
    shipped = result(
        await shop.admin.post(
            ADMIN + "order/ship", json=dict(**action(claim), carrier="测试快递", trackingNo=key())
        )
    )
    shop.sql(
        """UPDATE trade_order SET shipped_at=UTC_TIMESTAMP()-INTERVAL 16 DAY,
        auto_receive_at=UTC_TIMESTAMP()-INTERVAL 2 DAY,next_check_at=UTC_TIMESTAMP()-INTERVAL 2 DAY WHERE id=%s""",
        (order["id"],),
    )
    shop.sql("UPDATE infra_config_data SET value='30' WHERE id=10800000030001")
    try:
        await shop.run("trade.order.receive")
        shop.check(order, "PAID", (0, 0), "SHIPPED", "CREATE PAID CLAIM SHIP")
        assert shop.sql(
            "SELECT DATEDIFF(auto_receive_at,shipped_at) FROM trade_order WHERE id=%s",
            (order["id"],),
        ) == ((30,),)
        record = await shop.apply(shipped)
    finally:
        shop.sql("UPDATE infra_config_data SET value='14' WHERE id=10800000030001")
    await shop.run("trade.order.receive")
    shop.check(order, "PAID", (0, 0), "SHIPPED", "CREATE PAID CLAIM SHIP APPLY")
    req = dict(
        id=record["id"],
        orderVersion=record["orderVersion"],
        refundVersion=record["refundVersion"],
        decision="REJECT",
        reviewNote="驳回",
    )
    result(await shop.admin.post(ADMIN + "refund/review", json=req))
    shop.sql(
        "UPDATE trade_order SET next_check_at=UTC_TIMESTAMP()-INTERVAL 1 MINUTE WHERE id=%s",
        (order["id"],),
    )
    await shop.run("trade.order.receive")
    shop.check(
        order, "PAID", (0, 0), "COMPLETED", "CREATE PAID CLAIM SHIP APPLY REJECT AUTO_RECEIVE"
    )


async def test_unacknowledged_job_commit_stops_and_does_not_release_twice(shop, monkeypatch):
    order = await shop.create()
    result(
        await shop.member.post(
            "/app-api/pay/order/close", json=dict(id=order["payOrderId"], version=1)
        )
    )
    shop.sql(
        "UPDATE trade_order SET next_check_at=UTC_TIMESTAMP()-INTERVAL 1 DAY WHERE id=%s",
        (order["id"],),
    )
    with shop.ctx.execution():
        db = shop.ctx.container.get(SessionProvider)
    original = db.transaction

    @asynccontextmanager
    async def lost_ack(*args, **kwargs):
        outer = not db.in_transaction()
        async with original(*args, **kwargs) as session:
            yield session
        if outer:
            raise DatabaseException().set_outcome(TransactionOutcome.UNKNOWN)

    with monkeypatch.context() as patch:
        patch.setattr(db, "transaction", lost_ack)
        with pytest.raises(JobResultUnknown):
            await shop.run("trade.order.reconcile")
    shop.check(order, "CLOSED", (1, 0), "CANCELLED", "CREATE CANCEL")
    await shop.run("trade.order.reconcile")
    shop.check(order, "CLOSED", (1, 0), "CANCELLED", "CREATE CANCEL")


@pytest.mark.parametrize("fault", ["order", "global", "unknown"])
async def test_defer_requires_confirmed_rollback_and_known_short_commit(shop, monkeypatch, fault):
    order = await shop.create()
    result(
        await shop.member.post(
            "/app-api/pay/order/close", json=dict(id=order["payOrderId"], version=1)
        )
    )
    shop.sql(
        "UPDATE trade_order SET next_check_at=UTC_TIMESTAMP()-INTERVAL 1 DAY WHERE id=%s",
        (order["id"],),
    )
    release = ProductStockApiImpl.release
    with shop.ctx.execution():
        db = shop.ctx.container.get(SessionProvider)
    transaction = db.transaction

    async def fail_after_release(api, *args):
        await release(api, *args)
        if fault == "global":
            raise ServiceException(GlobalErrorCodeConstants.ERROR_CONFIGURATION)
        raise ServiceException(Errors.FACT_MISMATCH)

    @asynccontextmanager
    async def lose_short_commit(*args, **kwargs):
        outer = not db.in_transaction()
        async with transaction(*args, **kwargs) as session:
            yield session
        if outer:
            raise DatabaseException().set_outcome(TransactionOutcome.UNKNOWN)

    with monkeypatch.context() as patch:
        patch.setattr(ProductStockApiImpl, "release", fail_after_release)
        if fault == "unknown":
            patch.setattr(db, "transaction", lose_short_commit)
            with pytest.raises(JobResultUnknown):
                await shop.run("trade.order.reconcile")
        elif fault == "global":
            with pytest.raises(ServiceException) as exc:
                await shop.run("trade.order.reconcile")
            assert exc.value.error_code == GlobalErrorCodeConstants.ERROR_CONFIGURATION
        else:
            assert str(Errors.FACT_MISMATCH.code) in await shop.run("trade.order.reconcile")
    shop.check(order, "CLOSED", (1, 1), "WAIT_PAY", "CREATE")
    assert shop.sql(
        "SELECT next_check_at>UTC_TIMESTAMP() FROM trade_order WHERE id=%s", (order["id"],)
    ) == ((fault != "global",),)
    shop.sql(
        "UPDATE trade_order SET next_check_at=UTC_TIMESTAMP()-INTERVAL 1 MINUTE WHERE id=%s",
        (order["id"],),
    )
    await shop.run("trade.order.reconcile")
    shop.check(order, "CLOSED", (1, 0), "CANCELLED", "CREATE CANCEL")


async def test_authorized_transfer_from_disabled_claimant(shop):
    order = await shop.paid("MANUAL")
    claim = result(await shop.other.post(ADMIN + "order/claim", json=action(order)))
    assigned = claim["claimedBy"]
    shop.sql("UPDATE system_users SET status=0 WHERE id=%s", (assigned,))
    try:
        assert shop.sql("SELECT status FROM system_users WHERE id=%s", (assigned,)) == ((0,),)
        transfer = await shop.admin.post(
            ADMIN + "order/release", json=dict(**action(claim), reason="接手未登记的订单")
        )
        new = result(transfer)
        assert transfer.json()["message"] == "请先与原办理人确认没有寄出"
        assert new["claimedBy"] != assigned and new["canComplete"]
        shop.check(order, "PAID", (1, 1), "FULFILLING", "CREATE PAID CLAIM RELEASE CLAIM")
    finally:
        shop.sql("UPDATE system_users SET status=1 WHERE id=%s", (assigned,))


@pytest.mark.parametrize("receive", [False, True], ids=["reconcile", "receive"])
@pytest.mark.parametrize("bad_count", [1, 50])
async def test_bad_orders_do_not_starve_the_batch_or_next_scan(
    shop, receive, bad_count, monkeypatch
):
    if receive:
        capability = "trade.order.receive"
        order = await shop.paid()
        claim = result(await shop.admin.post(ADMIN + "order/claim", json=action(order)))
        result(
            await shop.admin.post(
                ADMIN + "order/ship",
                json=dict(**action(claim), carrier="测试快递", trackingNo=key()),
            )
        )
        # 旧期限还在未来，当前 14 天已到期。失败单顺延游标时也须同步当前期限。
        shop.sql(
            """UPDATE trade_order SET shipped_at=UTC_TIMESTAMP()-INTERVAL 15 DAY,
                    auto_receive_at=UTC_TIMESTAMP()+INTERVAL 15 DAY,
                    next_check_at=UTC_TIMESTAMP()+INTERVAL 15 DAY WHERE id=%s""",
            (order["id"],),
        )
        before = ("PAID", (0, 0), "SHIPPED", "CREATE PAID CLAIM SHIP")
        after = ("PAID", (0, 0), "COMPLETED", "CREATE PAID CLAIM SHIP AUTO_RECEIVE")
    else:
        capability = "trade.order.reconcile"
        order = await shop.create()
        result(
            await shop.member.post(
                "/app-api/pay/order/close", json=dict(id=order["payOrderId"], version=1)
            )
        )
        shop.sql(
            "UPDATE trade_order SET next_check_at=UTC_TIMESTAMP()-INTERVAL 1 DAY WHERE id=%s",
            (order["id"],),
        )
        before = ("CLOSED", (1, 1), "WAIT_PAY", "CREATE")
        after = ("CLOSED", (1, 0), "CANCELLED", "CREATE CANCEL")
    # 复制同一检查时刻的候选，坏单 ID 更小，支付金额与交易相差一分。
    base = (1000 if receive else 2000) + bad_count * 10
    identifiers = list(range(base, base + bad_count))
    numbers = [key() for _ in identifiers]
    with shop.db.cursor() as cursor:
        for table, source in [("pay_order", order["payOrderId"]), ("trade_order", order["id"])]:
            cursor.execute(f"SELECT * FROM {table} WHERE id=%s", (source,))
            row = dict(
                zip([column[0] for column in cursor.description], cursor.fetchone(), strict=True)
            )
            rows = []
            for identifier, number in zip(identifiers, numbers, strict=True):
                if table == "pay_order":
                    row.update(id=identifier, biz_no=number, amount_fen=1598)
                else:
                    row.update(id=identifier, order_no=number, pay_order_id=identifier)
                rows.append(tuple(row.values()))
            placeholders = ",".join(["%s"] * len(row))
            cursor.executemany(f"INSERT INTO {table} VALUES ({placeholders})", rows)
    if receive:
        clock = now_utc().replace(minute=0, second=0) + timedelta(hours=1)
        monkeypatch.setattr(
            "module_trade.service.trade_command_service_impl.now_utc", lambda: clock
        )
    try:
        report = await shop.run(capability)
        assert f"失败 {bad_count} 条" in report and str(Errors.FACT_MISMATCH.code) in report
        if bad_count == 50:
            shop.check(order, *before)
            if receive:
                # 下一整点前 50 单也再次到期，第 51 单必须在本轮完成。
                clock += timedelta(hours=1)
                second = await shop.run(capability)
                assert "已检查 50 条" in second and "失败 49 条" in second
                assert shop.sql(
                    "SELECT completed_at FROM trade_order WHERE id=%s", (order["id"],)
                ) == ((clock,),)
            else:
                assert await shop.run(capability) == "已检查 1 条 / Checked 1 records"
        shop.check(order, *after)
        assert shop.sql(
            """SELECT COUNT(*) FROM trade_order o JOIN pay_order p ON p.id=o.pay_order_id
           WHERE o.id BETWEEN %s AND %s AND o.state=%s AND o.version=%s AND p.state=%s AND p.amount_fen=1598
           AND o.next_check_at>UTC_TIMESTAMP() AND (o.shipped_at IS NULL OR DATEDIFF(o.auto_receive_at,o.shipped_at)=14)
           AND NOT EXISTS (SELECT 1 FROM trade_order_log l WHERE l.order_id=o.id)""",
            (base, identifiers[-1], before[2], len(before[3].split()), before[0]),
        ) == ((bad_count,),)
    finally:
        shop.sql(
            "UPDATE trade_order SET next_check_at=UTC_TIMESTAMP()+INTERVAL 1 DAY WHERE id BETWEEN %s AND %s",
            (base, identifiers[-1]),
        )
