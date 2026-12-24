import secrets
from datetime import datetime
from typing import override

from framework.common.exception import ServiceException
from framework.starter_database.exception.transaction_outcome import TransactionOutcome
from framework.starter_database.public import DatabaseErrorCodes, DatabaseException
from framework.starter_di.public import Inject, service
from module_pay.channel.contract import Acceptance, PayFactReceiver, PaymentFact, RefundFact
from module_pay.dal.dataobject.pay_attempt_do import PayAttemptDO
from module_pay.dal.dataobject.pay_notice_do import PayNoticeDO
from module_pay.dal.dataobject.pay_order_do import PayOrderDO
from module_pay.dal.dataobject.pay_receipt_do import PayReceiptDO
from module_pay.dal.dataobject.pay_refund_do import PayRefundDO
from module_pay.definitions.constants.error_code_constants import ErrorCodeConstants as Errors
from module_pay.definitions.enums.channel_result_enum import ChannelResult
from module_pay.definitions.enums.event_type_enum import EventType
from module_pay.definitions.enums.product_enum import Product
from module_pay.service.pay_ledger_service import PayLedgerService


@service(interface=PayFactReceiver)
class PayFactReceiverImpl(PayFactReceiver):
    ledger: PayLedgerService = Inject()

    @override
    async def accept_payment(self, fact: PaymentFact) -> Acceptance:
        if isinstance(fact, RefundFact):
            return "REJECTED"
        return await self._accept(fact)

    @override
    async def accept_refund(self, fact: RefundFact) -> Acceptance:
        if not isinstance(fact, RefundFact):
            return "REJECTED"
        return await self._accept(fact)

    @staticmethod
    def _verified(fact: PaymentFact) -> bool:
        if fact.result != ChannelResult.SUCCESS:
            return False
        required = {"TRADE", "AMOUNT"}
        if fact.binding.product == Product.MOCK:
            required.update(("MOCK", "CURRENCY"))
        else:
            required.add("SIGNATURE")
        if isinstance(fact, RefundFact):
            required.update(("REFUND", "ORIGINAL_AMOUNT"))
            if fact.binding.product == Product.WX_NATIVE:
                required.add("MERCHANT")
                if not fact.channel_refund_no:
                    return False
        elif fact.binding.product != Product.MOCK:
            required.update(("MERCHANT", "APP"))
            if fact.binding.product == Product.WX_NATIVE:
                required.add("CURRENCY")
        return required <= fact.verified

    async def _accept(self, fact: PaymentFact) -> Acceptance:
        if not self._verified(fact):
            return "REJECTED"
        try:
            return await self._confirm(fact, verify_only=False)
        except ServiceException as exc:
            if exc.error_code == Errors.VERSION_CONFLICT:
                return "UNKNOWN"
            raise
        except DatabaseException as exc:
            # 写入冲突或提交应答丢失要先复核落库结果，禁止再插一份实收。
            if exc.error_code is not DatabaseErrorCodes.UNIQUE_VIOLATION and exc.outcome not in (
                TransactionOutcome.COMMITTED,
                TransactionOutcome.UNKNOWN,
            ):
                return "UNKNOWN"
        try:
            return await self._confirm(fact, verify_only=True)
        except DatabaseException:
            return "UNKNOWN"

    async def _take_over_expired_send[T: (PayAttemptDO, PayRefundDO)](
        self, row: T, *, verify_only: bool
    ) -> tuple[T, datetime | None]:
        # 只有独立回调可在持锁期间沿用同一次发送租约判断。主动请求仍须凭领取标识提交。
        ledger = self.ledger
        if (
            verify_only
            or ledger.claim.get() is not None
            or row.state != "SENDING"
            or row.lease_token is None
        ):
            return row, None
        now = ledger.now()
        if row.lease_until > now:
            return row, now
        mapper = ledger.attempts if isinstance(row, PayAttemptDO) else ledger.refunds
        changed = await mapper.expire_send(row.id, row.version, token=row.lease_token, now=now)
        current = ledger.require(await mapper.by_id(row.id, lock=True))
        if not changed:
            raise ServiceException(Errors.VERSION_CONFLICT)
        return current, now

    async def _confirm(self, fact: PaymentFact, *, verify_only: bool) -> Acceptance:
        ledger = self.ledger
        workload = ledger.security.current_workload()
        member_id = None
        if workload is not None:
            job = "pay.refund.sync" if isinstance(fact, RefundFact) else "pay.order.sync"
            ledger.workload(job if workload.capabilities == {job} else "pay.notify.accept")
        elif ledger.security.require().domain == "member" and not isinstance(fact, RefundFact):
            member_id = int(ledger.account("member"))
        else:
            ledger.account("admin")
        mapping = await ledger.attempts.by_out_trade_no(fact.out_trade_no)
        if mapping is None or mapping.out_trade_no != fact.out_trade_no:
            return "REJECTED"
        async with ledger.db.transaction():
            order = await ledger.order(mapping.order_id, member_id=member_id, lock=True)
            attempt = ledger.require(await ledger.attempts.by_id(mapping.id, lock=True))
            if (
                attempt.order_id != order.id
                or attempt.out_trade_no != fact.out_trade_no
                or attempt.channel_id != fact.binding.channel_id
            ):
                return "REJECTED"
            try:
                current = await ledger.binding(attempt.channel_id, order.app_id, lock=True)
            except ServiceException as exc:
                if exc.error_code == Errors.BINDING_INVALID:
                    # 当前节点尚无新引用时保留原号查证，不能据此冻结收款。
                    return "UNKNOWN"
                raise
            if fact.binding != current:
                # 轮换只允许改变引用。当前引用已由 binding 核实，旧引用也必须仍受管。
                if (
                    current.model_copy(update={"credential_ref": fact.binding.credential_ref})
                    != fact.binding
                ):
                    return "REJECTED"
                if not any(
                    item.product == current.product
                    and item.credential_ref == fact.binding.credential_ref
                    and item.merchant_no == current.merchant_no
                    and item.gateway_app_id == current.gateway_app_id
                    for item in ledger.credentials()
                ):
                    return "UNKNOWN"
            if isinstance(fact, RefundFact):
                return await self._refund(order, attempt.id, fact, verify_only)
            receipt = await ledger.receipts.by_trade(
                fact.binding.provider, fact.binding.merchant_no, fact.trade_no
            )
            if receipt is not None:
                receipt = ledger.require(await ledger.receipts.by_id(receipt.id, lock=True))
            attempt, checked_at = await self._take_over_expired_send(
                attempt, verify_only=verify_only
            )
            owns = checked_at is not None or ledger.owns(attempt, ledger.claim.get())
            paid_at = fact.occurred_at.replace(microsecond=0)
            if receipt is not None:
                if (
                    receipt.attempt_id,
                    receipt.amount_fen,
                    receipt.currency,
                    receipt.paid_at,
                    receipt.trade_no,
                ) == (attempt.id, fact.amount_fen, fact.currency, paid_at, fact.trade_no):
                    if receipt.disposition == "APPLIED" and (
                        order.paid_seq != attempt.seq_no
                        or attempt.state != "PAID"
                        or await ledger.notices.by_order_event(order.id, "PAID") is None
                    ):
                        return "UNKNOWN"
                    return "DUPLICATE"
                if not verify_only and (owns or order.paid_seq is not None):
                    await ledger.review(order)
                return "REJECTED"
            # 旧查询不能迁移任务。终态后的另一笔可信实收仍须独立记账并冻结履约。
            terminal = (
                order.paid_seq is not None
                or order.state == "CLOSED"
                or attempt.state in ("CLOSED", "FAILED")
            )
            if verify_only or (not terminal and not owns):
                return "UNKNOWN"
            review = (
                order.review_code is not None
                or order.state not in ("OPEN", "CLOSING")
                or attempt.state not in ("SENDING", "WAITING", "CLOSING", "UNKNOWN")
                or attempt.seq_no != order.attempt_count
                or (order.amount_fen, order.currency) != (fact.amount_fen, fact.currency)
            )
            await ledger.receipts.insert(
                PayReceiptDO(
                    attempt_id=attempt.id,
                    provider=fact.binding.provider,
                    merchant_no=fact.binding.merchant_no,
                    trade_no=fact.trade_no,
                    amount_fen=fact.amount_fen,
                    currency=fact.currency,
                    paid_at=paid_at,
                    disposition="REVIEW" if review else "APPLIED",
                    reason_code="FACT_MISMATCH" if review else None,
                )
            )
            if review:
                await ledger.review(order)
            else:
                await ledger.change_task(
                    attempt, checked_at=checked_at, state="PAID", next_check_at=None, last_code=None
                )
                await ledger.change_order(
                    order, state="PAID", paid_seq=attempt.seq_no, paid_at=paid_at
                )
                await self._event(order.id, EventType.PAID, None)
            return "COMMITTED"

    async def _refund(
        self, order: PayOrderDO, attempt_id: int, fact: RefundFact, verify_only: bool
    ) -> Acceptance:
        ledger = self.ledger
        if order.paid_seq is None:
            return "REJECTED"
        paid, receipt = await ledger.paid(order, lock=True)
        refund = await ledger.refunds.by_receipt(receipt.id, lock=True)
        if refund is None or refund.out_refund_no != fact.out_refund_no:
            return "REJECTED"
        refund, checked_at = await self._take_over_expired_send(refund, verify_only=verify_only)
        if checked_at is None and not ledger.owns(refund, ledger.claim.get()):
            return "UNKNOWN"
        when = fact.occurred_at.replace(microsecond=0)
        if (
            paid.id != attempt_id
            or refund.app_id != order.app_id
            or receipt.trade_no != fact.trade_no
            or receipt.merchant_no != fact.binding.merchant_no
            or receipt.provider != fact.binding.provider
            or receipt.currency != fact.currency
            or receipt.amount_fen != fact.original_amount_fen
            or receipt.amount_fen != refund.amount_fen
            or refund.amount_fen != fact.amount_fen
            or (
                refund.channel_refund_no is not None
                and refund.channel_refund_no != fact.channel_refund_no
            )
            or (refund.refunded_at is not None and refund.refunded_at != when)
        ):
            if not verify_only:
                await ledger.review(order)
            return "REJECTED"
        if refund.state == "SUCCESS":
            event = await ledger.notices.by_order_event(order.id, "REFUNDED")
            if event is None or event.refund_id != refund.id or order.state != "REFUNDED":
                return "UNKNOWN"
            return "DUPLICATE"
        if verify_only:
            return "UNKNOWN"
        if order.state != "REFUNDING" or refund.state not in ("SENDING", "PROCESSING", "UNKNOWN"):
            await ledger.review(order)
            return "REJECTED"
        await ledger.change_task(
            refund,
            checked_at=checked_at,
            state="SUCCESS",
            channel_refund_no=fact.channel_refund_no,
            refunded_at=when,
            next_check_at=None,
            last_code=None,
        )
        await ledger.change_order(order, state="REFUNDED")
        await self._event(order.id, EventType.REFUNDED, refund.id)
        return "COMMITTED"

    async def _event(self, order_id: int, event_type: EventType, refund_id: int | None) -> None:
        await self.ledger.notices.insert(
            PayNoticeDO(
                event_no=secrets.token_hex(16).upper(),
                order_id=order_id,
                refund_id=refund_id,
                event_type=event_type,
                state="PENDING",
                next_at=self.ledger.now(),
            )
        )
