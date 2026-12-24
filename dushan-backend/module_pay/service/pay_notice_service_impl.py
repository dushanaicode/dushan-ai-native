import secrets
from datetime import timedelta
from typing import override

from loguru import logger

from framework.common.exception import ServiceException
from framework.starter_database.exception.transaction_outcome import TransactionOutcome
from framework.starter_database.public import DatabaseException
from framework.starter_di.public import Inject, service
from framework.starter_security.bizlog.transaction_errors import (
    database_outcome,
    iter_transaction_errors,
)
from module_pay.config.pay_startup import PayStartup
from module_pay.controller.app.order.vo.pay_version_req_vo import PayVersionReqVO
from module_pay.dal.dataobject.pay_notice_do import PayNoticeDO
from module_pay.dal.dataobject.pay_notice_log_do import PayNoticeLogDO
from module_pay.definitions.constants.error_code_constants import ErrorCodeConstants as Errors
from module_pay.service.pay_ledger_service import PayLedgerService
from module_pay.service.pay_notice_service import PayNoticeService
from module_pay.spi.notice.pay_event import PayEvent
from module_pay.spi.notice.pay_notice_handler import PayNoticeHandler


@service(interface=PayNoticeService)
class PayNoticeServiceImpl(PayNoticeService):
    ledger: PayLedgerService = Inject()
    handlers: list[PayNoticeHandler] = Inject()

    async def _lock(self, mapping: PayNoticeDO) -> tuple[PayNoticeDO, PayEvent, bool, bool]:
        ledger = self.ledger
        order = await ledger.order(mapping.order_id, lock=True)
        app = ledger.require(await ledger.apps.by_id(order.app_id))
        _, receipt = await ledger.paid(order, lock=True)
        refund = None
        if mapping.event_type == "REFUNDED":
            refund = ledger.require(await ledger.refunds.by_receipt(receipt.id, lock=True))
            if (
                refund.app_id != app.id
                or refund.id != mapping.refund_id
                or refund.state != "SUCCESS"
                or refund.refunded_at is None
                or refund.amount_fen != receipt.amount_fen
                or order.state != "REFUNDED"
            ):
                raise ServiceException(Errors.FACT_MISMATCH)
        elif mapping.event_type != "PAID" or mapping.refund_id is not None:
            raise ServiceException(Errors.FACT_MISMATCH)
        handler = PayStartup.consumer(self.handlers, app.app_code)
        event = PayEvent(
            event_no=mapping.event_no,
            type=mapping.event_type,
            app_code=app.app_code,
            biz_no=order.biz_no,
            order_id=order.id,
            member_id=order.member_id,
            amount_fen=receipt.amount_fen,
            currency=receipt.currency,
            occurred_at=receipt.paid_at if refund is None else refund.refunded_at,
            refund_id=mapping.refund_id,
            biz_refund_no=None if refund is None else refund.biz_refund_no,
        )
        applied = await handler.is_applied(event)
        ready = order.review_code is None
        if refund is not None:
            paid = await ledger.notices.by_order_event(order.id, "PAID", lock=True)
            ready = ready and paid is not None and paid.state == "DONE"
        notice = ledger.require(await ledger.notices.by_id(mapping.id, lock=True))
        if (notice.order_id, notice.event_no, notice.event_type, notice.refund_id) != (
            order.id,
            mapping.event_no,
            mapping.event_type,
            mapping.refund_id,
        ):
            raise ServiceException(Errors.FACT_MISMATCH)
        return notice, event, ready, applied

    async def _transition(self, notice: PayNoticeDO, **values: object) -> None:
        ledger = self.ledger
        if not await ledger.notices.transition(
            notice.id,
            notice.version,
            notice.state,
            values,
            token=notice.lease_token,
            now=ledger.now(),
        ):
            ledger.require(await ledger.notices.by_id(notice.id, lock=True))
            raise ServiceException(Errors.VERSION_CONFLICT)

    async def _finish(
        self, log: PayNoticeLogDO, outcome: TransactionOutcome, code: str | None
    ) -> None:
        ledger = self.ledger
        if not await ledger.logs.finish(log.id, ledger.now(), outcome, code):
            ledger.require(await ledger.logs.by_id(log.id, lock=True))
            raise ServiceException(Errors.VERSION_CONFLICT)

    @staticmethod
    def _retryable(log: PayNoticeLogDO) -> bool:
        # 仅实际处理失败使用此组合。接管核账没有业务失败码。
        return (
            log.outcome in (TransactionOutcome.NOT_EXECUTED, TransactionOutcome.ROLLED_BACK)
            and log.result_code == "RESULT_UNKNOWN"
        )

    @override
    async def retry(self, req: PayVersionReqVO) -> None:
        ledger = self.ledger
        mapping = ledger.require(await ledger.notices.by_id(req.id))
        async with ledger.db.transaction():
            notice, _, ready, done = await self._lock(mapping)
            ledger.version(notice.version, req.version)
            if (
                notice.state not in ("RETRY", "DEAD", "UNKNOWN")
                or notice.attempts == 0
                or not ready
                or done
                or notice.lease_token is not None
            ):
                raise ServiceException(Errors.NOTICE_RETRY_DENIED)
            log = ledger.require(
                await ledger.logs.by_attempt(notice.id, notice.attempts, lock=True)
            )
            if not self._retryable(log):
                raise ServiceException(Errors.NOTICE_RETRY_DENIED)
            await self._transition(notice, state="RETRY", next_at=ledger.now())

    async def _claim(self, mapping: PayNoticeDO) -> PayNoticeDO | None:
        ledger = self.ledger
        async with ledger.db.transaction():
            notice, event, ready, done = await self._lock(mapping)
            now = ledger.now()
            if notice.version != mapping.version or notice.state == "DONE":
                return None
            stale = notice.lease_token is not None
            if stale and notice.lease_until > now:
                return None
            if not stale and (notice.next_at is None or notice.next_at > now):
                return None
            if stale or (notice.state == "UNKNOWN" and notice.last_code == "RESULT_UNKNOWN"):
                await self._recover(notice, ready=ready, done=done)
                return None
            if not ready or done:
                await self._transition(
                    notice,
                    state="UNKNOWN",
                    last_code="DEMO_CONFLICT" if event.app_code == "DEMO" else "FACT_MISMATCH",
                    next_at=ledger.next_check(0),
                )
                return None
            taken = await self._take(notice)
            if taken is None:
                return None
            return taken[0]

    async def _recover(self, notice: PayNoticeDO, *, ready: bool, done: bool) -> None:
        # _lock 已重锁原主单、业务事实和原通知，等待旧事务结束。此轮只核账，不消费。
        ledger = self.ledger
        logs = await ledger.logs.for_notice(notice.id, lock=True)
        stale = notice.lease_token is not None
        complete = (
            len(logs) == notice.attempts > 0
            and all(row.attempt_no == i for i, row in enumerate(logs, 1))
            and all(
                row.finished_at is not None
                and row.outcome
                in (
                    TransactionOutcome.NOT_EXECUTED,
                    TransactionOutcome.ROLLED_BACK,
                    TransactionOutcome.UNKNOWN,
                )
                for row in logs[:-1]
            )
            and (
                (stale and logs[-1].finished_at is None and logs[-1].outcome is None)
                or (
                    logs[-1].finished_at is not None
                    and logs[-1].outcome == TransactionOutcome.UNKNOWN
                    and logs[-1].result_code == "RESULT_UNKNOWN"
                )
            )
        )
        taken = await self._take(notice)
        if taken is None:
            return
        claimed, log = taken
        if ready and done:
            await self._transition(
                claimed, state="DONE", done_at=ledger.now(), last_code=None, next_at=None
            )
            await self._finish(log, TransactionOutcome.COMMITTED, None)
        elif ready and complete and notice.done_at is None:
            await self._transition(claimed, state="PENDING", last_code=None, next_at=ledger.now())
            await self._finish(log, TransactionOutcome.NOT_EXECUTED, None)
        else:
            await self._transition(
                claimed, state="UNKNOWN", last_code="FACT_MISMATCH", next_at=None
            )
            await self._finish(log, TransactionOutcome.NOT_EXECUTED, "FACT_MISMATCH")
            logger.warning("pay.notice {} UNKNOWN FACT_MISMATCH", notice.id)

    async def _take(self, notice: PayNoticeDO) -> tuple[PayNoticeDO, PayNoticeLogDO] | None:
        ledger = self.ledger
        now = ledger.now()
        stale = notice.lease_token is not None
        if not await ledger.notices.claim(
            notice.id,
            notice.version,
            notice.state,
            token=secrets.token_hex(16),
            now=now,
            until=now + timedelta(seconds=ledger.settings.lease_seconds),
        ):
            ledger.require(await ledger.notices.by_id(notice.id, lock=True))
            return None
        claimed = ledger.require(await ledger.notices.by_id(notice.id, lock=True))
        if stale:
            # 过期接管只核账。原事务仍未退出时，前面的主单锁会等待其最终结论。
            prior = await ledger.logs.by_attempt(claimed.id, claimed.attempts - 1, lock=True)
            if prior is not None and prior.finished_at is None:
                await self._finish(prior, TransactionOutcome.UNKNOWN, "RESULT_UNKNOWN")
        log = await ledger.logs.insert(
            PayNoticeLogDO(notice_id=claimed.id, attempt_no=claimed.attempts, started_at=now)
        )
        return claimed, log

    async def _stop_conflict(self, mapping: PayNoticeDO, code: str) -> None:
        ledger = self.ledger
        async with ledger.db.transaction():
            notice = ledger.require(await ledger.notices.by_id(mapping.id, lock=True))
            if notice.version != mapping.version:
                return
            taken = await self._take(notice)
            if taken is None:
                return
            claimed, log = taken
            await self._transition(claimed, state="DEAD", last_code=code, next_at=None)
            await self._finish(log, TransactionOutcome.NOT_EXECUTED, code)
        logger.warning("pay.notice {} DEAD {}", mapping.id, code)

    async def _consume(self, claim: PayNoticeDO) -> None:
        ledger = self.ledger
        async with ledger.db.transaction():
            notice, event, ready, done = await self._lock(claim)
            if (
                notice.version != claim.version
                or notice.lease_token != claim.lease_token
                or notice.state != "RUNNING"
                or notice.lease_until <= ledger.now()
            ):
                return
            log = ledger.require(
                await ledger.logs.by_attempt(notice.id, notice.attempts, lock=True)
            )
            if not ready or done:
                raise ServiceException(Errors.FACT_MISMATCH)
            handler = PayStartup.consumer(self.handlers, event.app_code)
            await handler.handle(event)
            await self._transition(
                notice, state="DONE", next_at=None, last_code=None, done_at=ledger.now()
            )
            await self._finish(log, TransactionOutcome.COMMITTED, None)

    async def _failure(
        self, claim: PayNoticeDO, outcome: TransactionOutcome, retryable: bool, conflict: str | None
    ) -> None:
        ledger = self.ledger
        async with ledger.db.transaction():
            try:
                notice, _, ready, done = await self._lock(claim)
            except ServiceException as exc:
                # 领取后业务事实发生矛盾，失败核账也可能读到同一矛盾。只收尾本次租约。
                conflict = self._conflict(exc)
                if conflict is None:
                    raise
                notice = ledger.require(await ledger.notices.by_id(claim.id, lock=True))
                ready = done = False
            log = ledger.require(await ledger.logs.by_attempt(notice.id, claim.attempts, lock=True))
            if notice.state == "DONE" and done and log.outcome == TransactionOutcome.COMMITTED:
                return
            if (
                notice.version != claim.version
                or notice.lease_token != claim.lease_token
                or notice.lease_until <= ledger.now()
            ):
                return
            if outcome in (TransactionOutcome.COMMITTED, TransactionOutcome.UNKNOWN) or done:
                outcome = TransactionOutcome.UNKNOWN
                state, code, due = "UNKNOWN", "RESULT_UNKNOWN", notice.lease_until
            elif conflict is not None:
                state, code, due = "DEAD", conflict, None
            elif ready and retryable:
                backoff = ledger.settings.notice_backoff_minutes
                failed = sum(
                    self._retryable(row) for row in await ledger.logs.for_notice(notice.id)
                )
                code = "RESULT_UNKNOWN"
                if failed < len(backoff):
                    state, due = "RETRY", ledger.now() + timedelta(minutes=backoff[failed])
                else:
                    state, due = "DEAD", None
            else:
                state, code, due = "DEAD", "NOTICE_RETRY_DENIED", None
            if state == "DEAD":
                logger.warning("pay.notice {} DEAD {}", notice.id, code)
            await self._transition(notice, state=state, last_code=code, next_at=due)
            await self._finish(log, outcome, code)

    @staticmethod
    def _conflict(exc: ServiceException) -> str | None:
        if exc.error_code == Errors.DEMO_CONFLICT:
            return "DEMO_CONFLICT"
        # 交易合同中的 FACT_MISMATCH 在此归并为支付侧核账码。
        if (
            exc.error_code in (Errors.FACT_MISMATCH, Errors.NOT_REFUNDABLE, Errors.NOT_FOUND)
            or exc.error_code.code == 1_008_004_000
        ):
            return "FACT_MISMATCH"
        return None

    @override
    async def dispatch(self, mapping: PayNoticeDO) -> None:
        self.ledger.workload("pay.notice.dispatch")
        try:
            claim = await self._claim(mapping)
        except ServiceException as exc:
            code = self._conflict(exc)
            if code is None:
                raise
            if database_outcome(iter_transaction_errors(exc)) not in (
                None,
                TransactionOutcome.ROLLED_BACK,
            ):
                raise
            await self._stop_conflict(mapping, code)
            return
        if claim is None:
            return
        try:
            await self._consume(claim)
        except (DatabaseException, ServiceException, TimeoutError, RuntimeError) as exc:
            errors = tuple(iter_transaction_errors(exc))
            outcome = database_outcome(errors)
            if outcome is None:
                # 业务异常退出受管事务，回滚异常会作为关联的数据库异常提供结论。
                outcome = TransactionOutcome.ROLLED_BACK
            retryable = all(
                error.retryable for error in errors if isinstance(error, DatabaseException)
            )
            conflict = self._conflict(exc) if isinstance(exc, ServiceException) else None
            await self._failure(claim, outcome, retryable, conflict)

    @override
    async def sweep(self) -> int:
        ledger = self.ledger
        ledger.workload("pay.notice.dispatch")
        due = await ledger.notices.due(ledger.now(), ledger.settings.scan_batch_size)
        for notice in due:
            await self.dispatch(notice)
        return len(due)
