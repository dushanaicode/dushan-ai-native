from datetime import timedelta
from unittest.mock import AsyncMock

import pytest

from framework.common.exception import ServiceException
from module_pay.controller.app.order.vo.pay_version_req_vo import PayVersionReqVO
from module_pay.definitions.constants.error_code_constants import ErrorCodeConstants as Errors
from module_pay.definitions.enums.channel_result_enum import ChannelResult
from module_pay.definitions.enums.product_enum import Product


async def test_demo_end_to_end(trade):
    t = trade
    result = await t.waiting()
    assert result.action == "MOCK" and result.payload == f"mockpay:{result.attempt_id}"
    with t.member():
        replay = await t.orders.submit(t.submit)
        assert replay.action == "NONE" and replay.payload is None
    pending = await t.demo.mock_pay(t.mark)
    assert pending.order_state == "PAID" and not pending.paid and not pending.refunded
    assert await t.demo.mock_pay(t.mark) == pending
    assert await t.count("demos", "orders", "attempts", "receipts", "notices", "logs") == [
        1,
        1,
        1,
        1,
        1,
        0,
    ]
    assert await t.dispatch() == 1
    paid = await t.demo.get(t.id)
    assert paid.paid and not paid.refunded and paid.version == 2
    body = await t.refund_body()
    refund = await t.demo.refund(body)
    assert refund.state == "SUCCESS" and refund.amount_fen == 12345
    assert await t.demo.refund(body) == refund
    assert await t.dispatch() == 1
    assert await t.dispatch() == 0
    final = await t.demo.get(t.id)
    assert final.paid and final.refunded and final.version == 3 and final.order_state == "REFUNDED"
    assert len(t.channel.submits) == len(t.channel.refunds) == 1
    assert t.channel.submits[0] == t.channel.refunds[0].payment
    assert await t.count("receipts", "refunds", "notices", "logs") == [1, 1, 2, 2]
    for kind in ("PAID", "REFUNDED"):
        event = await t.ledger.notices.by_order_event(t.order, kind)
        assert event.state == "DONE" and event.attempts == 1
        assert (await t.ledger.logs.by_attempt(event.id, 1)).outcome == "committed"
        t.job.capabilities = {"pay.notice.dispatch"}
        await t.notices.dispatch(event)
    assert await t.demo.get(t.id) == final


async def denied(operation, code):
    with pytest.raises(ServiceException) as exc:
        await operation
    assert exc.value.error_code == code


async def test_full_key_comparison_precedes_versions(trade):
    t = trade
    row = await t.waiting()
    t.orders.members.lock_enabled_user.return_value = False
    assert int((await t.demo.create(t.create)).id) == t.id
    for change in (dict(member_id=202), dict(title="其他"), dict(amount_fen=1)):
        await denied(t.demo.create(t.create.model_copy(update=change)), Errors.KEY_CONFLICT)
    t.user.account_id = "102"
    await denied(t.demo.create(t.create), Errors.KEY_CONFLICT)
    t.orders.members.lock_enabled_user.assert_awaited_once_with(t.create.member_id)
    t.user.account_id = "101"
    with t.member():
        await denied(
            t.orders.submit(t.submit.model_copy(update={"product": Product.ALI_PC})),
            Errors.KEY_CONFLICT,
        )
        await denied(
            t.orders.submit(t.submit.model_copy(update={"request_key": "C" * 32})),
            Errors.VERSION_CONFLICT,
        )
        await denied(
            t.orders.submit(
                t.submit.model_copy(update={"version": row.version, "request_key": "D" * 32})
            ),
            Errors.ATTEMPT_ACTIVE,
        )
    for change in (dict(version=9), dict(order_version=9)):
        await denied(t.demo.mock_pay(t.mark.model_copy(update=change)), Errors.VERSION_CONFLICT)
    assert (await t.channel.query(t.channel.submits[0])).result == "PROCESSING"
    await t.demo.mock_pay(t.mark)
    await denied(t.demo.refund(await t.refund_body()), Errors.NOT_REFUNDABLE)
    await t.dispatch()
    body = await t.refund_body()
    for change in (dict(version=1), dict(order_version=1)):
        await denied(t.demo.refund(body.model_copy(update=change)), Errors.VERSION_CONFLICT)
    await denied(
        t.demo.refunds.create_refund(
            "DEMO", t.order, body.biz_refund_no, 1, body.reason_code, body.order_version
        ),
        Errors.INVALID_AMOUNT,
    )
    assert not t.channel.refunds
    row = await t.demo.refunds.create_refund(
        "DEMO", t.order, body.biz_refund_no, 12345, body.reason_code, body.order_version
    )
    assert int((await t.demo.refund(body)).id) == row.id
    await denied(
        t.demo.refund(body.model_copy(update={"reason_code": "ORDER_ERROR"})), Errors.KEY_CONFLICT
    )
    await denied(
        t.demo.refund(body.model_copy(update={"biz_refund_no": "F" * 32})), Errors.REFUND_EXISTS
    )
    t.user.account_id = "102"
    await denied(t.demo.refund(body), Errors.KEY_CONFLICT)
    assert len(t.channel.refunds) == 1


async def test_initial_demo_write_failure_rolls_back_order(trade, monkeypatch):
    t = trade
    with monkeypatch.context() as m:
        m.setattr(t.ledger.demos, "insert", AsyncMock(side_effect=RuntimeError("controlled")))
        with pytest.raises(RuntimeError, match="controlled"):
            await t.new()
    assert await t.count("orders", "demos") == [0, 0]
    await t.new()
    assert await t.count("orders", "demos") == [1, 1]


@pytest.mark.parametrize("case", ["late", "second", "amount"])
async def test_review_preserves_every_attributable_charge(trade, case):
    t = trade
    row = await t.waiting()
    request = t.channel.submits[0]
    fact = t.channel._payment(request, ChannelResult.SUCCESS)
    if case == "late":
        with t.member():
            req = PayVersionReqVO(id=str(t.order), version=row.version)
            await t.orders.sync(req, member=True, close=True)
            await t.orders.sync(req, member=True, close=True)
    elif case == "second":
        await t.demo.mock_pay(t.mark)
        fact = fact.model_copy(update={"trade_no": "M9999"})
    else:
        fact = fact.model_copy(update={"amount_fen": 1})
    assert await t.receiver.accept_payment(fact) == "COMMITTED"
    assert await t.receiver.accept_payment(fact) == "DUPLICATE"
    order = await t.ledger.order(t.order)
    assert order.state == {"late": "CLOSED", "second": "PAID", "amount": "OPEN"}[case]
    assert order.review_code == "FACT_MISMATCH"
    receipts = await t.ledger.receipts.for_attempt(request.attempt_id)
    assert [r.disposition for r in receipts] == (
        ["APPLIED", "REVIEW"] if case == "second" else ["REVIEW"]
    )
    await t.dispatch()
    demo = await t.demo.get(t.id)
    assert not demo.paid and not demo.can_mock_pay and not demo.can_refund
    assert await t.count("notices", "refunds") == [int(case == "second"), 0]


async def test_reject_invalid_signature_evidence_and_binding(trade):
    t = trade
    await t.waiting()
    fact = await t.channel.mark(t.channel.submits[0])
    notice = t.channel._notify(fact)
    for change in (
        dict(body=notice.body + b" "),
        dict(headers=()),
        dict(headers=notice.headers * 2),
    ):
        await denied(
            t.channel.parse_notify(notice.model_copy(update=change)), Errors.PROTOCOL_INVALID
        )
    for change in (
        dict(binding=fact.binding.model_copy(update={"channel_id": 123})),
        dict(verified={"MOCK"}),
        dict(out_trade_no="INVALID"),
    ):
        assert await t.receiver.accept_payment(fact.model_copy(update=change)) == "REJECTED"
    assert await t.count("receipts", "notices") == [0, 0]
    assert (await t.ledger.order(t.order)).review_code is None


async def test_expiry_without_attempt_and_disabled_channel_during_payment(trade):
    t = trade
    await t.new()
    t.job.capabilities = {"pay.order.sync"}
    await t.update(t.ledger.orders, t.order, expires_at=t.ledger.now() - timedelta(seconds=1))
    with t.member():
        await denied(t.orders.submit(t.submit), Errors.ORDER_EXPIRED)
    await t.orders.sweep()
    assert (await t.ledger.order(t.order)).state == "CLOSED"
    t.create = t.create.model_copy(update={"request_key": "F" * 32})
    await t.waiting()
    binding = t.channel.submits[0].binding
    await t.update(t.ledger.channels, binding.channel_id, status=0)
    await t.update(t.ledger.apps, binding.app_id, status=0)
    await t.demo.mock_pay(t.mark)
    t.job.capabilities = set()
    await t.dispatch()
    assert (await t.demo.refund(await t.refund_body())).state == "SUCCESS"
    await t.dispatch()
    assert (await t.demo.get(t.id)).refunded


async def test_refund_key_cannot_move_to_another_demo_order(trade):
    t = trade
    original = await t.paid()
    await t.demo.refund(original)
    t.create = t.create.model_copy(update={"request_key": "F" * 32})
    await t.new()
    await denied(t.demo.refund(await t.refund_body()), Errors.KEY_CONFLICT)
    assert len(t.channel.refunds) == 1


async def test_external_trade_cannot_be_bound_twice(trade):
    t = trade
    await t.paid()
    first = await t.channel.query(t.channel.submits[0])
    t.create = t.create.model_copy(update={"request_key": "D" * 32})
    await t.waiting()
    conflict = first.model_copy(update={"out_trade_no": t.channel.submits[1].out_trade_no})
    assert await t.receiver.accept_payment(conflict) == "REJECTED"
    assert (await t.demo.get(t.id)).review_required
    assert await t.count("receipts", "notices") == [1, 1]
    assert await t.receiver.accept_payment(first) == "DUPLICATE"
