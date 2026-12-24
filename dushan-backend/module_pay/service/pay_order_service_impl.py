import secrets
from datetime import timedelta
from typing import override

from loguru import logger
from sqlalchemy import select

from framework.common.exception import ServiceException
from framework.starter_database.exception.transaction_outcome import TransactionOutcome
from framework.starter_database.public import DatabaseException
from framework.starter_di.public import Inject, service
from framework.starter_security.bizlog.transaction_errors import (
    database_outcome,
    iter_transaction_errors,
)
from framework.starter_security.public import SecurityErrorCodes, SecurityException
from module_member.api.user.member_user_api import MemberUserApi
from module_pay.api.order.dto.pay_order_resp_dto import PayOrderRespDTO
from module_pay.channel.contract import PayFactReceiver, PaymentAction, PaymentFact, PaymentRequest
from module_pay.channel.mock.mock_channel import MockChannel
from module_pay.controller.admin.demo_order.vo.pay_demo_order_mock_pay_req_vo import (
    PayDemoOrderMockPayReqVO,
)
from module_pay.controller.admin.order.vo.mock_pay_req_vo import MockPayReqVO
from module_pay.controller.app.order.vo.pay_submit_req_vo import PaySubmitReqVO
from module_pay.controller.app.order.vo.pay_submit_resp_vo import PaySubmitRespVO
from module_pay.controller.app.order.vo.pay_version_req_vo import PayVersionReqVO
from module_pay.dal.dataobject.pay_attempt_do import PayAttemptDO
from module_pay.dal.dataobject.pay_channel_do import PayChannelDO
from module_pay.dal.dataobject.pay_order_do import PayOrderDO
from module_pay.definitions.constants.error_code_constants import ErrorCodeConstants as Errors
from module_pay.definitions.constants.pay_permissions import PayPermissions as Perm
from module_pay.definitions.constants.pay_types import AppCode
from module_pay.definitions.enums.action_enum import Action
from module_pay.definitions.enums.channel_result_enum import ChannelResult
from module_pay.definitions.enums.product_enum import Product
from module_pay.service.pay_ledger_service import PayLedgerService
from module_pay.service.pay_order_service import PayOrderService


@service(interface=PayOrderService)
class PayOrderServiceImpl(PayOrderService):
    ledger: PayLedgerService = Inject()
    members: MemberUserApi = Inject()
    receiver: PayFactReceiver = Inject()

    @staticmethod
    def _dto(row: PayOrderDO, app_code: AppCode) -> PayOrderRespDTO:
        return PayOrderRespDTO(
            order_id=row.id,
            app_code=app_code,
            biz_no=row.biz_no,
            member_id=row.member_id,
            amount_fen=row.amount_fen,
            currency=row.currency,
            state=row.state,
            version=row.version,
            expires_at=row.expires_at,
            paid_at=row.paid_at,
            closed_at=row.closed_at,
            has_applied_receipt=row.paid_seq is not None,
            review_required=row.review_code is not None,
        )

    async def _creator(self, app_code: AppCode) -> str:
        if app_code == "DEMO":
            return await self.ledger.admin(Perm.DEMO_ORDER_QUERY, Perm.DEMO_ORDER_CREATE)
        if app_code == "TRADE":
            return self.ledger.account("member")
        raise ServiceException(Errors.NOT_FOUND)

    async def _lock_by_business(self, app_id: int, biz_no: str) -> PayOrderDO | None:
        # 同应用由应用锁串行。仅命中时按主键锁定，避免空索引间隙互锁。
        order_id = await self.ledger.orders.id_by_business(app_id, biz_no)
        if order_id is None:
            return None
        order = await self.ledger.order(order_id, lock=True)
        if (order.app_id, order.biz_no) != (app_id, biz_no):
            raise ServiceException(Errors.FACT_MISMATCH)
        return order

    @override
    async def lock_business(self, app_code: AppCode, biz_no: str) -> PayOrderRespDTO | None:
        ledger = self.ledger
        account = await self._creator(app_code)
        app = ledger.require(await ledger.apps.by_code(app_code, lock=True))
        row = await self._lock_by_business(app.id, biz_no)
        if row is None:
            return None
        owner = row.creator if app_code == "DEMO" else str(row.member_id)
        if owner != account:
            raise ServiceException(Errors.NOT_FOUND)
        return self._dto(row, app_code)

    @override
    async def create(
        self,
        app_code: AppCode,
        biz_no: str,
        member_id: int,
        subject: str,
        amount_fen: int,
        currency: str,
    ) -> PayOrderRespDTO:
        ledger = self.ledger
        creator = await self._creator(app_code)
        if app_code == "TRADE":
            if str(member_id) != creator:
                raise ServiceException(Errors.NOT_FOUND)
            if subject != "商城订单" + biz_no:
                raise ServiceException(Errors.FACT_MISMATCH)
        # 应用锁保留到调用方提交业务记录，防止同一业务键重复建单。
        app = ledger.require(await ledger.apps.by_code(app_code, lock=True))
        order = await self._lock_by_business(app.id, biz_no)
        if order is not None:
            if (
                order.creator if app_code == "DEMO" else str(order.member_id),
                order.member_id,
                order.subject,
                order.amount_fen,
                order.currency,
            ) != (creator, member_id, subject, amount_fen, currency):
                raise ServiceException(Errors.KEY_CONFLICT)
            return self._dto(order, app_code)
        if not await self.members.lock_enabled_user(member_id):
            raise ServiceException(Errors.MEMBER_UNAVAILABLE)
        if not app.status:
            raise ServiceException(Errors.APP_DISABLED)
        if app_code == "TRADE" and not any(
            channel.status == 1 and ledger.valid(channel)
            for channel in await ledger.channels.bindings(app.id, lock=True)
        ):
            raise ServiceException(Errors.CHANNEL_UNAVAILABLE)
        row = await ledger.orders.insert(
            PayOrderDO(
                app_id=app.id,
                biz_no=biz_no,
                member_id=member_id,
                subject=subject,
                amount_fen=amount_fen,
                currency=currency,
                state="OPEN",
                expires_at=ledger.now() + timedelta(minutes=15),
            )
        )
        return self._dto(row, app_code)

    @override
    async def get_order(self, app_code: AppCode, order_id: int, lock: bool) -> PayOrderRespDTO:
        ledger = self.ledger
        workload = ledger.security.current_workload()
        member_id = None
        if workload is not None:
            if (
                app_code != "TRADE"
                or workload.audience != "module_trade"
                or workload.capabilities not in ({"trade.order.reconcile"}, {"trade.order.receive"})
            ):
                raise SecurityException(SecurityErrorCodes.DENIED)
        elif ledger.security.require().domain == "member":
            member_id = int(ledger.account("member"))
        else:
            await ledger.admin(Perm.DEMO_ORDER_QUERY if app_code == "DEMO" else "trade:order:query")
        app = ledger.require(await ledger.apps.by_code(app_code))
        order = await ledger.order(order_id, member_id=member_id, lock=lock)
        if order.app_id != app.id:
            raise ServiceException(Errors.NOT_FOUND)
        return self._dto(order, app_code)

    @override
    async def close_order(self, app_code: AppCode, order_id: int, version: int) -> PayOrderRespDTO:
        ledger = self.ledger
        ledger.require_no_transaction()
        member_id = None
        if ledger.security.require().domain == "member":
            member_id = int(ledger.account("member"))
        else:
            extra = ("trade:order:query", "trade:order:cancel") if app_code == "TRADE" else ()
            await ledger.admin(Perm.ORDER_QUERY, Perm.ORDER_CLOSE, *extra)
        app = ledger.require(await ledger.apps.by_code(app_code))
        await self._reconcile(
            order_id, member_id=member_id, version=version, close=True, app_id=app.id
        )
        row = await ledger.order(order_id, member_id=member_id)
        if row.app_id != app.id:
            raise ServiceException(Errors.NOT_FOUND)
        return self._dto(row, app_code)

    @override
    def eligible(self, order: PayOrderDO, channel: PayChannelDO) -> bool:
        if channel.app_id != order.app_id or channel.status != 1 or not self.ledger.valid(channel):
            return False
        remaining = order.expires_at - self.ledger.now()
        if channel.product == Product.WX_NATIVE:
            return remaining >= timedelta(minutes=1) and len(order.subject.encode()) <= 127
        return remaining > timedelta(0)

    async def _prepare(self, req: PaySubmitReqVO, member_id: int) -> tuple[int, bool]:
        ledger = self.ledger
        async with ledger.db.transaction():
            order = await ledger.order(req.order_id, member_id=member_id, lock=True)
            original = await ledger.attempts.by_request(order.id, req.request_key, lock=True)
            if original is not None:
                channel = ledger.require(await ledger.channels.by_id(original.channel_id))
                if channel.product != req.product or channel.app_id != order.app_id:
                    raise ServiceException(Errors.KEY_CONFLICT)
                return original.id, original.state == "PREPARED"
            ledger.version(order.version, req.version)
            if order.review_code is not None:
                raise ServiceException(Errors.REVIEW_REQUIRED)
            if order.state != "OPEN":
                raise ServiceException(Errors.NOT_PAYABLE)
            if order.expires_at <= ledger.now():
                raise ServiceException(Errors.ORDER_EXPIRED)
            current = await ledger.last(order, lock=True)
            if current is not None and current.state not in ("FAILED", "CLOSED"):
                raise ServiceException(Errors.ATTEMPT_ACTIVE)
            app = ledger.require(await ledger.apps.by_id(order.app_id))
            if not app.status:
                raise ServiceException(Errors.APP_DISABLED)
            channel = await ledger.channels.by_product(order.app_id, req.product)
            if channel is None or not self.eligible(order, channel):
                raise ServiceException(Errors.CHANNEL_UNAVAILABLE)
            seq = order.attempt_count + 1
            await ledger.change_order(order, attempt_count=seq)
            row = await ledger.attempts.insert(
                PayAttemptDO(
                    order_id=order.id,
                    seq_no=seq,
                    channel_id=channel.id,
                    request_key=req.request_key,
                    out_trade_no=secrets.token_hex(16).upper(),
                    state="PREPARED",
                    expires_at=order.expires_at,
                    next_check_at=order.expires_at,
                )
            )
            return row.id, True

    async def _send(
        self, req: PaySubmitReqVO, member_id: int, attempt_id: int
    ) -> PaymentAction | None:
        ledger = self.ledger
        reserved = None
        try:
            async with ledger.db.transaction():
                order = await ledger.order(req.order_id, member_id=member_id, lock=True)
                row = ledger.require(await ledger.attempts.by_id(attempt_id, lock=True))
                if (
                    row.state != "PREPARED"
                    or order.state != "OPEN"
                    or order.review_code is not None
                ):
                    return None
                app = ledger.require(await ledger.apps.by_id(order.app_id))
                channel = ledger.require(await ledger.channels.by_id(row.channel_id))
                if not app.status or not self.eligible(order, channel):
                    await ledger.change_task(
                        row, state="FAILED", last_code="CHANNEL_UNAVAILABLE", next_check_at=None
                    )
                    return None
                request = await ledger.payment(order, row)
                reserved = await ledger.claim_send(row)
        except DatabaseException as exc:
            # 外调前只补偿本次领取。事务回滚后，另一发送者可以复用原号和版本。
            if reserved is None or database_outcome(iter_transaction_errors(exc)) not in (
                TransactionOutcome.COMMITTED,
                TransactionOutcome.UNKNOWN,
            ):
                raise
            async with ledger.db.transaction():
                order = await ledger.order(req.order_id, member_id=member_id, lock=True)
                row = ledger.require(await ledger.attempts.by_id(attempt_id, lock=True))
                if (
                    row.order_id == order.id
                    and row.state == "SENDING"
                    and row.out_trade_no == request.out_trade_no
                    and ledger.owns(row, reserved)
                ):
                    await ledger.change_task(row, state="PREPARED", next_check_at=row.expires_at)
            return None
        action = None
        error = None
        fact = None
        try:
            result = await ledger.driver(req.product).submit(request)
        except (ServiceException, TimeoutError) as exc:
            error = exc
        else:
            if (
                result.payment_action.attempt_id == attempt_id
                and result.payment_action.product == req.product
            ):
                action = result.payment_action
                fact = result.fact
        try:
            unsent = ledger.unsent_code(req.product, error)
            if unsent is not None:
                await ledger.record_unsent(req.order_id, request, reserved, unsent)
                return None
            accepted = await self._record(request, fact, reserved, error=error)
        except DatabaseException:
            # 未发补写仍失败或其他回写异常时只读主库。仅领取紧随的 WAITING 能交付原动作。
            try:
                owner = await ledger.orders.by_member(req.order_id, member_id)
                current = await ledger.attempts.by_request(req.order_id, req.request_key)
            except DatabaseException:
                raise ServiceException(Errors.RESULT_UNKNOWN) from None
            if (
                owner is None
                or owner.app_id != request.binding.app_id
                or (owner.amount_fen, owner.currency) != (request.amount_fen, request.currency)
                or current is None
                or current.id != attempt_id
                or current.order_id != owner.id
                or current.request_key != req.request_key
                or current.out_trade_no != request.out_trade_no
                or current.channel_id != request.binding.channel_id
                or current.version < reserved[1]
                or (current.version == reserved[1] and current.lease_token != reserved[2])
            ):
                raise ServiceException(Errors.RESULT_UNKNOWN) from None
            accepted = (
                current.state == "WAITING"
                and current.version == reserved[1] + 1
                and current.lease_token is None
                and current.last_code is None
                and fact is not None
                and fact.binding == request.binding
                and fact.out_trade_no == request.out_trade_no
                and fact.result == ChannelResult.PROCESSING
                and fact.failure is None
            )
        return action if accepted else None

    @override
    async def submit(self, req: PaySubmitReqVO) -> PaySubmitRespVO:
        ledger = self.ledger
        ledger.require_no_transaction()
        member = int(ledger.account("member"))
        action = None
        try:
            attempt_id, send = await self._prepare(req, member)
        except DatabaseException as exc:
            outcome = database_outcome(iter_transaction_errors(exc))
            if outcome in (TransactionOutcome.NOT_EXECUTED, TransactionOutcome.ROLLED_BACK):
                raise
            # 不确定发送边界时仅回读，不补发凭据。
            owner = await ledger.order(req.order_id, member_id=member)
            previous = await ledger.attempts.by_request(req.order_id, req.request_key)
            if previous is None:
                raise ServiceException(Errors.RESULT_UNKNOWN) from None
            channel = ledger.require(await ledger.channels.by_id(previous.channel_id))
            if channel.product != req.product or channel.app_id != owner.app_id:
                raise ServiceException(Errors.KEY_CONFLICT) from None
            attempt_id = previous.id
        else:
            if send:
                action = await self._send(req, member, attempt_id)
        try:
            order = await ledger.order(req.order_id, member_id=member)
            row = ledger.require(await ledger.attempts.by_id(attempt_id))
        except DatabaseException:
            raise ServiceException(Errors.RESULT_UNKNOWN) from None
        if (
            order.state != "OPEN"
            or order.review_code is not None
            or row.state != "WAITING"
            or row.expires_at <= ledger.now()
        ):
            action = None
        return PaySubmitRespVO(
            order_id=order.id,
            attempt_id=row.id,
            product=req.product,
            state=order.state,
            attempt_state=row.state,
            version=order.version,
            expires_at=row.expires_at,
            action=Action.NONE if action is None else action.action,
            payload=None if action is None else action.payload,
        )

    async def _record(
        self,
        request: PaymentRequest,
        fact: PaymentFact | None,
        claim: tuple[int, int, str],
        *,
        error: ServiceException | TimeoutError | None = None,
    ) -> bool:
        """只有首个发送者的受理结果可交付新凭据。"""
        ledger = self.ledger
        code = "PROVIDER_UNAVAILABLE" if fact is None else fact.failure
        if isinstance(error, ServiceException) and error.error_code == Errors.FACT_MISMATCH:
            code = "FACT_MISMATCH"
        if fact is not None and (
            fact.binding != request.binding or fact.out_trade_no != request.out_trade_no
        ):
            code = "FACT_MISMATCH"
            fact = None
        if fact is not None and fact.result == ChannelResult.SUCCESS:
            token = ledger.claim.set(claim)
            try:
                accepted = await self.receiver.accept_payment(fact)
            finally:
                ledger.claim.reset(token)
            if accepted in ("COMMITTED", "DUPLICATE"):
                return False
            code = "RESULT_UNKNOWN" if accepted == "UNKNOWN" else "FACT_MISMATCH"
            fact = None
        mapping = ledger.require(await ledger.attempts.by_id(request.attempt_id))
        async with ledger.db.transaction():
            order = await ledger.order(mapping.order_id, lock=True)
            row = ledger.require(await ledger.attempts.by_id(request.attempt_id, lock=True))
            if (
                order.state not in ("OPEN", "CLOSING")
                or order.review_code is not None
                or row.state not in ledger.attempts.active_states
            ):
                return False
            if row.out_trade_no != request.out_trade_no or not ledger.owns(row, claim):
                return False
            sending = row.state == "SENDING"
            closing = order.state == "CLOSING"
            result = ChannelResult.UNKNOWN if fact is None else fact.result
            if code == "FACT_MISMATCH" or (
                fact is not None
                and (
                    (fact.amount_fen is not None and fact.amount_fen != request.amount_fen)
                    or (fact.currency is not None and fact.currency != request.currency)
                )
            ):
                await ledger.review(order)
                await ledger.change_task(
                    row, state="UNKNOWN", last_code="FACT_MISMATCH", next_check_at=None
                )
                return False
            if result == ChannelResult.CLOSED and code is not None:
                result = ChannelResult.UNKNOWN
            if (
                result == ChannelResult.CLOSED
                and request.binding.product == Product.ALI_PC
                and ledger.now() < row.expires_at
            ):
                result = ChannelResult.UNKNOWN
            if result == ChannelResult.REJECTED and closing:
                # 关单请求被拒不能证明旧凭据失效。
                result = ChannelResult.UNKNOWN
            if result in (ChannelResult.CLOSED, ChannelResult.REJECTED):
                state = "FAILED" if result == ChannelResult.REJECTED else "CLOSED"
                await ledger.change_task(row, state=state, last_code=code, next_check_at=None)
                if closing:
                    await ledger.change_order(order, state="CLOSED", closed_at=ledger.now())
                return False
            state = (
                "UNKNOWN"
                if result == ChannelResult.UNKNOWN or code is not None
                else ("CLOSING" if closing else "WAITING")
            )
            await ledger.change_task(
                row, state=state, last_code=code, next_check_at=ledger.next_check(row.check_count)
            )
            return sending and state == "WAITING"

    async def _reconcile(
        self,
        order_id: int,
        *,
        member_id: int | None,
        version: int | None,
        close: bool,
        scheduled: PayAttemptDO | None = None,
        app_id: int | None = None,
    ) -> None:
        ledger = self.ledger
        ledger.require_no_transaction()
        manual = version is not None
        async with ledger.db.transaction():
            order = await ledger.order(order_id, member_id=member_id, lock=True)
            if app_id is not None and order.app_id != app_id:
                raise ServiceException(Errors.NOT_FOUND)
            if order.review_code is not None:
                if scheduled is not None:
                    row = ledger.require(await ledger.attempts.by_id(scheduled.id, lock=True))
                    if row.order_id == order.id and row.version == scheduled.version:
                        await ledger.suspend_review(row)
                elif close and manual:
                    raise ServiceException(Errors.REVIEW_REQUIRED)
                return
            if order.state not in ("OPEN", "CLOSING"):
                if close and manual and order.state != "CLOSED":
                    raise ServiceException(Errors.NOT_CANCELLABLE)
                return
            if close and order.state == "CLOSING" and manual:
                return
            if manual:
                ledger.version(order.version, version)
            row = await ledger.last(order, lock=True)
            if scheduled is not None and (
                row is None or (row.id, row.version) != (scheduled.id, scheduled.version)
            ):
                return
            closing = close or order.state == "CLOSING" or order.expires_at <= ledger.now()
            if row is None or row.state in ("PREPARED", "FAILED", "CLOSED"):
                if closing:
                    if row is not None and row.state == "PREPARED":
                        await ledger.change_task(row, state="CLOSED", next_check_at=None)
                    await ledger.change_order(order, state="CLOSED", closed_at=ledger.now())
                return
            if closing and order.state == "OPEN":
                await ledger.change_order(order, state="CLOSING")
            if not await ledger.claim_query(row, manual=manual):
                return
            row = ledger.require(await ledger.attempts.by_id(row.id, lock=True))
            claim = (row.id, row.version, row.lease_token)
            try:
                request = await ledger.payment(order, row)
            except ServiceException as exc:
                if (
                    manual
                    or exc.error_code != Errors.BINDING_INVALID
                    or not await ledger.missing_reference(order, row, None)
                ):
                    raise
                await ledger.change_task(
                    row,
                    state="UNKNOWN",
                    last_code="BINDING_INVALID",
                    next_check_at=ledger.next_check(row.check_count),
                )
                logger.warning("pay.order {} BINDING_INVALID", order.id)
                return
        driver = ledger.driver(request.binding.product)
        try:
            fact = await driver.query(request)
            if (
                closing
                and fact.result == ChannelResult.PROCESSING
                and fact.failure is None
                and (fact.amount_fen is None or fact.amount_fen == request.amount_fen)
                and (fact.currency is None or fact.currency == request.currency)
                and fact.out_trade_no == request.out_trade_no
                and fact.binding == request.binding
                and ("SIGNATURE" in fact.verified or "MOCK" in fact.verified)
            ):
                current = ledger.require(await ledger.attempts.by_id(row.id))
                if (
                    current.id,
                    current.version,
                    current.lease_token,
                ) != claim or current.lease_until <= ledger.now():
                    return
                fact = await driver.close(request)
        except (ServiceException, TimeoutError) as exc:
            await self._record(request, None, claim, error=exc)
            return
        await self._record(request, fact, claim)

    @override
    async def mock_pay(self, req: MockPayReqVO | PayDemoOrderMockPayReqVO) -> None:
        ledger = self.ledger
        ledger.require_no_transaction()
        if isinstance(req, PayDemoOrderMockPayReqVO):
            await ledger.admin(Perm.DEMO_ORDER_QUERY, Perm.DEMO_ORDER_MOCK_PAY)
            mapping = ledger.require(await ledger.demos.by_id(req.id))
            order_id, app_code = mapping.pay_order_id, "DEMO"
        else:
            await ledger.admin(Perm.ORDER_QUERY, Perm.ORDER_MOCK_PAY)
            order_id, app_code = req.id, "TRADE"
        driver = ledger.driver(Product.MOCK)
        if not isinstance(driver, MockChannel):
            raise ServiceException(Errors.ENVIRONMENT_DENIED)
        app = ledger.require(await ledger.apps.by_code(app_code))
        async with ledger.db.transaction():
            order = await ledger.order(order_id, lock=True)
            if order.app_id != app.id:
                raise ServiceException(Errors.MOCK_MARK_DENIED)
            attempt = await ledger.last(order, lock=True)
            if attempt is None or attempt.id != req.attempt_id:
                raise ServiceException(Errors.MOCK_MARK_DENIED)
            request = await ledger.payment(order, attempt)
            if request.binding.product != Product.MOCK:
                raise ServiceException(Errors.MOCK_MARK_DENIED)
            receipt = await ledger.receipts.by_trade("MOCK", "MOCK", f"M{attempt.id}", lock=True)
            if isinstance(req, PayDemoOrderMockPayReqVO):
                demo = ledger.require(await ledger.demos.by_id(req.id, lock=True))
                ledger.check_demo(order, demo)
            if receipt is not None:
                if (
                    receipt.attempt_id != attempt.id
                    or receipt.disposition != "APPLIED"
                    or receipt.amount_fen != order.amount_fen
                    or receipt.paid_at != order.paid_at
                    or receipt.currency != order.currency
                    or order.paid_seq != attempt.seq_no
                    or attempt.state != "PAID"
                ):
                    raise ServiceException(Errors.MOCK_MARK_DENIED)
            else:
                if isinstance(req, PayDemoOrderMockPayReqVO):
                    ledger.version(demo.version, req.version)
                    ledger.version(order.version, req.order_version)
                    if demo.paid:
                        raise ServiceException(Errors.MOCK_MARK_DENIED)
                else:
                    ledger.version(order.version, req.version)
                if (
                    order.state != "OPEN"
                    or order.review_code is not None
                    or attempt.state != "WAITING"
                    or min(attempt.expires_at, order.expires_at) <= ledger.now()
                ):
                    raise ServiceException(Errors.MOCK_MARK_DENIED)
        if receipt is None:
            fact = await driver.mark(request)
            accepted = await self.receiver.accept_payment(fact)
            if accepted == "UNKNOWN":
                raise ServiceException(Errors.RESULT_UNKNOWN)
            if accepted == "REJECTED":
                raise ServiceException(Errors.MOCK_MARK_DENIED)

    @override
    async def sync(self, req: PayVersionReqVO, *, member: bool, close: bool) -> None:
        if not member and close:
            await self.close_order("DEMO", req.id, req.version)
            return
        member_id = int(self.ledger.account("member")) if member else None
        await self._reconcile(req.id, member_id=member_id, version=req.version, close=close)

    @override
    async def sweep(self) -> int:
        ledger = self.ledger
        ledger.workload("pay.order.sync")
        now = ledger.now()
        limit = ledger.settings.scan_batch_size
        attempts = await ledger.attempts.due(now, limit)
        for row in attempts:
            await self._reconcile(
                row.order_id, member_id=None, version=None, close=False, scheduled=row
            )
        # 已在 CLOSING 的单按尝试的退避时间查询，不能反复挤占后面到期主单的名额。
        expired = await ledger.orders.read_from_primary(
            select(PayOrderDO.id)
            .where(
                PayOrderDO.state == "OPEN",
                PayOrderDO.expires_at <= now,
                PayOrderDO.review_code.is_(None),
            )
            .order_by(PayOrderDO.expires_at, PayOrderDO.id)
            .limit(limit)
        )
        orders = expired.scalars().all()
        for identifier in orders:
            await self._reconcile(identifier, member_id=None, version=None, close=True)
        return len(attempts) + len(orders)
