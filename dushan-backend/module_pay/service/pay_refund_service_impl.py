import secrets
from typing import override

from loguru import logger

from framework.common.exception import ServiceException
from framework.starter_database.exception.transaction_outcome import TransactionOutcome
from framework.starter_database.public import DatabaseErrorCodes, DatabaseException
from framework.starter_di.public import Inject, service
from framework.starter_security.bizlog.transaction_errors import (
    database_outcome,
    iter_transaction_errors,
)
from module_pay.api.refund.dto.pay_refund_resp_dto import PayRefundRespDTO
from module_pay.channel.contract import PayFactReceiver, RefundRequest
from module_pay.config.pay_startup import PayStartup
from module_pay.dal.dataobject.pay_order_do import PayOrderDO
from module_pay.dal.dataobject.pay_refund_do import PayRefundDO
from module_pay.definitions.constants.error_code_constants import ErrorCodeConstants as Errors
from module_pay.definitions.constants.pay_permissions import PayPermissions as Perm
from module_pay.definitions.constants.pay_types import AppCode
from module_pay.definitions.enums.channel_result_enum import ChannelResult
from module_pay.definitions.enums.refund_reason_enum import RefundReason
from module_pay.service.pay_ledger_service import PayLedgerService
from module_pay.service.pay_refund_service import PayRefundService
from module_pay.spi.notice.pay_notice_handler import PayNoticeHandler


@service(interface=PayRefundService)
class PayRefundServiceImpl(PayRefundService):
    ledger: PayLedgerService = Inject()
    receiver: PayFactReceiver = Inject()
    handlers: list[PayNoticeHandler] = Inject()

    @staticmethod
    def _dto(row: PayRefundDO, order_id: int) -> PayRefundRespDTO:
        return PayRefundRespDTO(
            id=row.id,
            order_id=order_id,
            biz_refund_no=row.biz_refund_no,
            amount_fen=row.amount_fen,
            currency="CNY",
            reason_code=row.reason_code,
            state=row.state,
            refunded_at=row.refunded_at,
            version=row.version,
        )

    async def _reader(self, app_code: AppCode) -> int | None:
        ledger = self.ledger
        if ledger.security.require().domain == "member":
            return int(ledger.account("member"))
        if app_code == "TRADE":
            await ledger.admin("trade:order:query", "trade:refund:query")
        else:
            await ledger.admin(Perm.REFUND_QUERY)
        return None

    async def _visible(
        self, app_id: int, row: PayRefundDO, member_id: int | None
    ) -> PayRefundRespDTO:
        ledger = self.ledger
        if row.app_id != app_id:
            raise ServiceException(Errors.NOT_FOUND)
        order = await ledger.order(await ledger.refund_order_id(row), member_id=member_id)
        if order.app_id != app_id:
            raise ServiceException(Errors.NOT_FOUND)
        return self._dto(row, order.id)

    @override
    async def get(self, app_code: AppCode, refund_id: int) -> PayRefundRespDTO:
        ledger = self.ledger
        member_id = await self._reader(app_code)
        app = ledger.require(await ledger.apps.by_code(app_code))
        row = ledger.require(await ledger.refunds.by_id(refund_id))
        return await self._visible(app.id, row, member_id)

    @override
    async def get_by_business(
        self, app_code: AppCode, biz_refund_no: str
    ) -> PayRefundRespDTO | None:
        ledger = self.ledger
        member_id = await self._reader(app_code)
        app = ledger.require(await ledger.apps.by_code(app_code))
        row = await ledger.refunds.by_business(app.id, biz_refund_no)
        if row is None:
            return None
        return await self._visible(app.id, row, member_id)

    async def _authorize(self, app_code: AppCode, *, retry: bool) -> str:
        demo = self.demo_request.get()
        if app_code == "TRADE":
            if demo is not None:
                raise ServiceException(Errors.DEMO_CONFLICT)
            extra = (Perm.REFUND_RETRY,) if retry else ()
            return await self.ledger.admin(
                "trade:order:query",
                "trade:refund:query",
                "trade:refund:review",
                Perm.ORDER_QUERY,
                Perm.REFUND_QUERY,
                Perm.REFUND_CREATE,
                *extra,
            )
        if app_code != "DEMO":
            raise ServiceException(Errors.NOT_FOUND)
        if retry:
            return await self.ledger.admin(Perm.REFUND_QUERY, Perm.REFUND_RETRY)
        return await self.ledger.admin(
            Perm.REFUND_QUERY,
            Perm.REFUND_CREATE,
            Perm.ORDER_QUERY if demo is None else Perm.DEMO_ORDER_QUERY,
        )

    async def _verify(
        self, app_code: AppCode, order: PayOrderDO, key: str, reason: RefundReason
    ) -> None:
        ledger = self.ledger
        app = ledger.require(await ledger.apps.by_id(order.app_id))
        if app.app_code != app_code:
            raise ServiceException(Errors.NOT_FOUND)
        handler = PayStartup.consumer(self.handlers, app.app_code)
        await handler.verify_refund_approval(
            order.id, order.biz_no, order.member_id, key, order.amount_fen, order.currency, reason
        )
        # 业务行之后才锁通知。未消费的付款不能作为出款依据。
        paid = await ledger.notices.by_order_event(order.id, "PAID", lock=True)
        if paid is None or paid.state != "DONE":
            raise ServiceException(Errors.NOT_REFUNDABLE)

    async def _previous(
        self, app_id: int, key: str, creator: str, order_id: int, amount: int, reason: RefundReason
    ) -> PayRefundDO | None:
        ledger = self.ledger
        refund = await ledger.refunds.by_business(app_id, key)
        if refund is None:
            return None
        if (
            refund.creator != creator
            or refund.amount_fen != amount
            or refund.reason_code != reason
            or await ledger.refund_order_id(refund) != order_id
        ):
            raise ServiceException(Errors.KEY_CONFLICT)
        # 回读只认原主单已入账的实收，其他到账记录不能代替。
        order = await ledger.order(order_id)
        _, receipt = await ledger.paid(order)
        if order.app_id != app_id or receipt.id != refund.receipt_id:
            raise ServiceException(Errors.FACT_MISMATCH)
        return refund

    @override
    async def create(
        self,
        app_code: AppCode,
        order_id: int,
        biz_refund_no: str,
        amount_fen: int,
        reason_code: RefundReason,
        version: int,
    ) -> PayRefundRespDTO:
        ledger = self.ledger
        ledger.require_no_transaction()
        creator = await self._authorize(app_code, retry=False)
        app_id = None
        try:
            async with ledger.db.transaction():
                # 与购买重放一致，先锁应用，避免插入退款时外键检查反向等待。
                app_id = ledger.require(await ledger.apps.by_code(app_code, lock=True)).id
                order = await ledger.order(order_id, lock=True)
                if order.app_id != app_id:
                    raise ServiceException(Errors.NOT_FOUND)
                previous = await self._previous(
                    app_id, biz_refund_no, creator, order_id, amount_fen, reason_code
                )
                if previous is not None:
                    return self._dto(previous, order_id)
                attempt, receipt = await ledger.paid(order, lock=True)
                # 主单和实收已锁。查空时不锁跨应用共享的唯一索引间隙。
                refund_id = await ledger.refunds.id_by_receipt(receipt.id)
                if refund_id is not None:
                    existing = ledger.require(await ledger.refunds.by_id(refund_id, lock=True))
                    if existing.app_id != app_id or existing.receipt_id != receipt.id:
                        raise ServiceException(Errors.FACT_MISMATCH)
                    raise ServiceException(Errors.REFUND_EXISTS)
                ledger.version(order.version, version)
                if order.review_code is not None:
                    raise ServiceException(Errors.REVIEW_REQUIRED)
                if order.state != "PAID":
                    raise ServiceException(Errors.NOT_REFUNDABLE)
                if receipt.amount_fen != amount_fen:
                    raise ServiceException(
                        Errors.INVALID_AMOUNT if app_code == "DEMO" else Errors.FACT_MISMATCH
                    )
                payment = await ledger.payment(order, attempt)
                if (receipt.provider, receipt.merchant_no) != (
                    payment.binding.provider,
                    payment.binding.merchant_no,
                ):
                    raise ServiceException(Errors.FACT_MISMATCH)
                await self._verify(app_code, order, biz_refund_no, reason_code)
                row = await ledger.refunds.insert(
                    PayRefundDO(
                        app_id=app_id,
                        receipt_id=receipt.id,
                        biz_refund_no=biz_refund_no,
                        out_refund_no=secrets.token_hex(16).upper(),
                        amount_fen=amount_fen,
                        reason_code=reason_code,
                        state="PREPARED",
                        next_check_at=ledger.next_check(0),
                    )
                )
                await ledger.change_order(order, state="REFUNDING")
                identifier = row.id
        except DatabaseException as exc:
            outcome = database_outcome(iter_transaction_errors(exc))
            if app_id is None or (
                exc.error_code is not DatabaseErrorCodes.UNIQUE_VIOLATION
                and outcome in (TransactionOutcome.NOT_EXECUTED, TransactionOutcome.ROLLED_BACK)
            ):
                raise
            existing = await self._previous(
                app_id, biz_refund_no, creator, order_id, amount_fen, reason_code
            )
            if existing is None:
                if outcome in (TransactionOutcome.NOT_EXECUTED, TransactionOutcome.ROLLED_BACK):
                    raise
                raise ServiceException(Errors.RESULT_UNKNOWN) from None
            return self._dto(existing, order_id)
        return await self._result(app_code, identifier, order_id, retry=None)

    async def _result(
        self, app_code: AppCode, identifier: int, order_id: int, *, retry: int | None
    ) -> PayRefundRespDTO:
        ledger = self.ledger
        snapshot = await self._send(app_code, identifier, order_id, retry=retry)
        if snapshot is None:
            try:
                snapshot = ledger.require(await ledger.refunds.by_id(identifier))
            except DatabaseException:
                raise ServiceException(Errors.RESULT_UNKNOWN) from None
        return self._dto(snapshot, order_id)

    async def _send(
        self, app_code: AppCode, identifier: int, order_id: int, *, retry: int | None
    ) -> PayRefundDO | None:
        ledger = self.ledger
        if app_code == "TRADE" and retry is None:
            await self._authorize(app_code, retry=False)
        reserved = None
        try:
            async with ledger.db.transaction():
                order = await ledger.order(order_id, lock=True)
                attempt, receipt = await ledger.paid(order, lock=True)
                row = ledger.require(await ledger.refunds.by_id(identifier, lock=True))
                if order.review_code is not None:
                    raise ServiceException(Errors.REVIEW_REQUIRED)
                if retry is not None:
                    ledger.version(row.version, retry)
                    if row.state != "FAILED" or order.state != "PAID":
                        raise ServiceException(Errors.RETRY_DENIED)
                elif row.state != "PREPARED" or order.state != "REFUNDING":
                    return
                request = await ledger.refund_request(order, attempt, receipt, row)
                await self._verify(
                    app_code, order, row.biz_refund_no, RefundReason(row.reason_code)
                )
                if retry is not None:
                    await ledger.change_order(order, state="REFUNDING")
                key, receipt_id, creator, reason = (
                    row.biz_refund_no,
                    receipt.id,
                    row.creator,
                    row.reason_code,
                )
                reserved = await ledger.claim_send(row)
        except DatabaseException as exc:
            # 外调前只补偿本次领取。事务回滚后，另一发送者可以复用原号和版本。
            if reserved is None or database_outcome(iter_transaction_errors(exc)) not in (
                TransactionOutcome.COMMITTED,
                TransactionOutcome.UNKNOWN,
            ):
                raise
            async with ledger.db.transaction():
                order = await ledger.order(order_id, lock=True)
                _, receipt = await ledger.paid(order, lock=True)
                row = ledger.require(await ledger.refunds.by_id(identifier, lock=True))
                if (
                    order.state == "REFUNDING"
                    and row.receipt_id == receipt.id
                    and row.state == "SENDING"
                    and row.out_refund_no == request.out_refund_no
                    and ledger.owns(row, reserved)
                ):
                    await ledger.change_task(
                        row, state="FAILED", next_check_at=None, last_code="PROVIDER_UNAVAILABLE"
                    )
                    await ledger.change_order(order, state="PAID")
            return
        try:
            await self._invoke(order_id, request, reserved, send=True)
        except DatabaseException:
            # 回写仍未核清，只认原业务键和原实收下的同号退款。
            try:
                current = await ledger.refunds.by_business(request.payment.binding.app_id, key)
            except DatabaseException:
                raise ServiceException(Errors.RESULT_UNKNOWN) from None
            if (
                current is None
                or current.id != identifier
                or current.receipt_id != receipt_id
                or current.creator != creator
                or current.reason_code != reason
                or current.biz_refund_no != key
                or current.out_refund_no != request.out_refund_no
                or current.amount_fen != request.amount_fen
                or current.version < reserved[1]
                or (current.version == reserved[1] and current.lease_token != reserved[2])
            ):
                raise ServiceException(Errors.RESULT_UNKNOWN) from None
            return current
        return None

    @override
    async def retry(self, app_code: AppCode, refund_id: int, version: int) -> PayRefundRespDTO:
        ledger = self.ledger
        ledger.require_no_transaction()
        await self._authorize(app_code, retry=True)
        app = ledger.require(await ledger.apps.by_code(app_code))
        row = ledger.require(await ledger.refunds.by_id(refund_id))
        if row.app_id != app.id:
            raise ServiceException(Errors.NOT_FOUND)
        return await self._result(
            app_code, row.id, await ledger.refund_order_id(row), retry=version
        )

    @override
    async def sync(
        self, identifier: int, version: int | None, *, scheduled: PayRefundDO | None = None
    ) -> None:
        ledger = self.ledger
        ledger.require_no_transaction()
        mapping = ledger.require(await ledger.refunds.by_id(identifier))
        order_id = await ledger.refund_order_id(mapping)
        async with ledger.db.transaction():
            order = await ledger.order(order_id, lock=True)
            if order.state != "REFUNDING":
                return
            attempt, receipt = await ledger.paid(order, lock=True)
            row = ledger.require(await ledger.refunds.by_id(identifier, lock=True))
            if (
                row.app_id != order.app_id
                or row.receipt_id != receipt.id
                or row.amount_fen != receipt.amount_fen
            ):
                raise ServiceException(Errors.FACT_MISMATCH)
            if scheduled is not None and row.version != scheduled.version:
                return
            # 复核只阻断新出款，在途退款仍按原号核实。
            if order.review_code is not None and row.state == "PREPARED":
                if scheduled is not None:
                    await ledger.suspend_review(row)
                return
            if version is not None:
                ledger.version(row.version, version)
            if row.state == "PREPARED":
                # 外调前必须先完成 SENDING 的提交，遗留 PREPARED 有未发证据。
                if row.next_check_at <= ledger.now():
                    await ledger.change_task(
                        row, state="FAILED", next_check_at=None, last_code="PROVIDER_UNAVAILABLE"
                    )
                    await ledger.change_order(order, state="PAID")
                return
            if not await ledger.claim_query(row, manual=version is not None):
                return
            row = ledger.require(await ledger.refunds.by_id(identifier, lock=True))
            try:
                request = await ledger.refund_request(order, attempt, receipt, row)
            except ServiceException as exc:
                if (
                    scheduled is None
                    or exc.error_code != Errors.BINDING_INVALID
                    or not await ledger.missing_reference(order, attempt, receipt)
                ):
                    raise
                await ledger.change_task(
                    row,
                    state="UNKNOWN",
                    last_code="BINDING_INVALID",
                    next_check_at=ledger.next_check(row.check_count),
                )
                logger.warning("pay.refund {} BINDING_INVALID", row.id)
                return
            expected = (row.id, row.version, row.lease_token)
        await self._invoke(order_id, request, expected, send=False)

    async def _invoke(
        self, order_id: int, request: RefundRequest, expected: tuple[int, int, str], *, send: bool
    ) -> None:
        ledger = self.ledger
        identifier = expected[0]
        channel = ledger.driver(request.payment.binding.product)
        unsent = None
        try:
            fact = await channel.refund(request) if send else await channel.query_refund(request)
        except (TimeoutError, ServiceException) as exc:
            if send:
                unsent = ledger.unsent_code(request.payment.binding.product, exc)
            fact = None
            code = (
                "FACT_MISMATCH"
                if isinstance(exc, ServiceException) and exc.error_code == Errors.FACT_MISMATCH
                else "PROVIDER_UNAVAILABLE"
            )
        else:
            code = fact.failure
        if unsent is not None:
            await ledger.record_unsent(order_id, request, expected, unsent)
            return
        if fact is not None and (
            fact.binding != request.payment.binding
            or fact.out_trade_no != request.payment.out_trade_no
            or fact.out_refund_no != request.out_refund_no
        ):
            code = "FACT_MISMATCH"
            fact = None
        if fact is not None and fact.result == ChannelResult.SUCCESS:
            scope = ledger.claim.set(expected)
            try:
                accepted = await self.receiver.accept_refund(fact)
            finally:
                ledger.claim.reset(scope)
            if accepted in ("COMMITTED", "DUPLICATE"):
                return
            code = "RESULT_UNKNOWN" if accepted == "UNKNOWN" else "FACT_MISMATCH"
            fact = None
        async with ledger.db.transaction():
            order = await ledger.order(order_id, lock=True)
            if (
                order.state == "REFUNDED"
                and send
                and fact is not None
                and fact.result == ChannelResult.PROCESSING
                and fact.failure is None
                and fact.channel_refund_no is not None
                and {"SIGNATURE", "TRADE", "REFUND", "AMOUNT", "ORIGINAL_AMOUNT"} <= fact.verified
            ):
                # 成功回调先提交。原申请的验签响应只能提供冲突证据，不能再迁移退款。
                paid, receipt = await ledger.paid(order, lock=True)
                row = ledger.require(await ledger.refunds.by_id(identifier, lock=True))
                if (
                    paid.id == request.payment.attempt_id
                    and paid.channel_id == fact.binding.channel_id
                    and paid.out_trade_no == fact.out_trade_no
                    and receipt.trade_no == request.trade_no == fact.trade_no
                    and receipt.provider == fact.binding.provider
                    and receipt.merchant_no == fact.binding.merchant_no
                    and row.app_id == order.app_id == fact.binding.app_id
                    and row.receipt_id == receipt.id
                    and row.out_refund_no == fact.out_refund_no
                    and row.state == "SUCCESS"
                    and row.channel_refund_no is not None
                    and row.channel_refund_no != fact.channel_refund_no
                ):
                    await ledger.review(order)
                return
            row = ledger.require(await ledger.refunds.by_id(identifier, lock=True))
            if (
                order.state != "REFUNDING"
                or row.out_refund_no != request.out_refund_no
                or not ledger.owns(row, expected)
            ):
                return
            if code == "FACT_MISMATCH" or (
                fact is not None
                and (
                    (
                        fact.channel_refund_no is not None
                        and row.channel_refund_no is not None
                        and fact.channel_refund_no != row.channel_refund_no
                    )
                    or (fact.trade_no is not None and fact.trade_no != request.trade_no)
                    or (
                        fact.original_amount_fen is not None
                        and fact.original_amount_fen != request.payment.amount_fen
                    )
                    or (fact.amount_fen is not None and fact.amount_fen != request.amount_fen)
                    or (fact.currency is not None and fact.currency != request.payment.currency)
                )
            ):
                await ledger.review(order)
                await ledger.change_task(
                    row,
                    state="UNKNOWN",
                    next_check_at=ledger.next_check(row.check_count),
                    last_code="FACT_MISMATCH",
                )
                return
            if fact is not None and fact.result == ChannelResult.REJECTED:
                await ledger.change_task(
                    row,
                    state="FAILED",
                    next_check_at=None,
                    last_code=code,
                )
                await ledger.change_order(order, state="PAID")
            else:
                processing = fact is not None and fact.result == ChannelResult.PROCESSING
                values = {}
                if (
                    processing
                    and row.channel_refund_no is None
                    and fact.channel_refund_no is not None
                ):
                    values["channel_refund_no"] = fact.channel_refund_no
                await ledger.change_task(
                    row,
                    state="PROCESSING" if processing else "UNKNOWN",
                    next_check_at=ledger.next_check(row.check_count),
                    last_code=code,
                    **values,
                )

    @override
    async def sweep(self) -> int:
        ledger = self.ledger
        ledger.workload("pay.refund.sync")
        tasks = await ledger.refunds.due(ledger.now(), ledger.settings.scan_batch_size)
        for task in tasks:
            await self.sync(task.id, None, scheduled=task)
        return len(tasks)
