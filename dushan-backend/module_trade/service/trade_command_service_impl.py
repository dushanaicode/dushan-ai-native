from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from datetime import datetime, timedelta
from typing import override

from framework.common.exception import ServiceException
from framework.starter_database.exception.transaction_outcome import TransactionOutcome
from framework.starter_database.public import DatabaseErrorCodes, DatabaseException, SessionProvider
from framework.starter_di.public import Inject, service
from framework.starter_job.public import JobResultUnknown
from framework.starter_security.bizlog.transaction_errors import (
    database_outcome,
    iter_transaction_errors,
)
from framework.starter_security.public import SecurityContext, SecurityErrorCodes, SecurityException
from module_pay.api.order.pay_order_api import PayOrderApi
from module_pay.api.refund.pay_refund_api import PayRefundApi
from module_pay.definitions.constants.error_code_constants import ErrorCodeConstants as PayErrors
from module_product.api.stock.product_stock_api import ProductStockApi
from module_product.definitions.constants.error_code_constants import (
    ErrorCodeConstants as ProductErrors,
)
from module_trade.controller.vo.trade_req_vo import (
    ApplyRefundReqVO,
    ApproveRefundReqVO,
    CancelOrderReqVO,
    CompleteOrderReqVO,
    CreateOrderReqVO,
    OrderActionReqVO,
    ReleaseOrderReqVO,
    ResumeRefundReqVO,
    RetryRefundReqVO,
    ReviewRefundReqVO,
    ShipOrderReqVO,
)
from module_trade.controller.vo.trade_resp_vo import (
    AdminOrderDetailRespVO,
    ApplyRefundRespVO,
    CreateOrderRespVO,
    MemberOrderDetailRespVO,
    RefundDetailRespVO,
)
from module_trade.convert.trade_convert import created
from module_trade.dal.dataobject.trade_order_do import TradeOrderDO
from module_trade.dal.dataobject.trade_order_log_do import TradeOrderLogDO
from module_trade.dal.dataobject.trade_refund_do import TradeRefundDO
from module_trade.dal.mapper.trade_order_log_mapper import TradeOrderLogMapper
from module_trade.dal.mapper.trade_order_mapper import TradeOrderMapper
from module_trade.dal.mapper.trade_refund_mapper import TradeRefundMapper
from module_trade.definitions.constants.error_code_constants import ErrorCodeConstants as Errors
from module_trade.definitions.constants.trade_job_constants import (
    ORDER_RECEIVE,
    ORDER_RECONCILE,
    RECONCILE_INTERVAL_MINUTES,
)
from module_trade.definitions.constants.trade_permission_constants import TradePermissions as Perm
from module_trade.service.bo.trade_state_bo import (
    Operator,
    Payment,
    TradeState,
    create_step,
    fulfillment_action,
    fulfillment_permission,
    order_step,
    require_version,
    required_permissions,
)
from module_trade.service.trade_command_service import TradeCommandService
from module_trade.service.trade_query_service import TradeQueryService
from module_trade.util.trade_fact_utils import check_application, check_payment
from module_trade.util.trade_transition_utils import advance, changed, now_utc


@service(interface=TradeCommandService)
class TradeCommandServiceImpl(TradeCommandService):
    db: SessionProvider = Inject()
    security: SecurityContext = Inject()
    orders: TradeOrderMapper = Inject()
    refunds: TradeRefundMapper = Inject()
    logs: TradeOrderLogMapper = Inject()
    stock: ProductStockApi = Inject()
    pay_orders: PayOrderApi = Inject()
    pay_refunds: PayRefundApi = Inject()
    query: TradeQueryService = Inject()

    @asynccontextmanager
    async def _transaction(self) -> AsyncIterator[None]:
        if self.db.in_transaction():
            raise RuntimeError("trade.command.outer_transaction")
        try:
            async with self.db.transaction():
                yield
        except DatabaseException as exc:
            if exc.outcome in (TransactionOutcome.UNKNOWN, TransactionOutcome.COMMITTED):
                # 禁止越过不明确的提交点调用渠道，交给原键、原号和日志核对。
                raise ServiceException(Errors.RESULT_UNKNOWN) from exc
            raise

    def _member(self) -> Operator:
        return Operator("MEMBER", self.query.account("member"), frozenset(), None)

    async def _admin(self, permissions: tuple[str, ...]) -> Operator:
        return Operator("ADMIN", await self.query.admin(permissions), frozenset(permissions), None)

    async def _mapping(self, identifier: int, actor: Operator) -> TradeOrderDO:
        if actor.actor == "MEMBER":
            row = await self.orders.by_member(identifier, actor.identifier)
        else:
            row = await self.orders.by_id(identifier)
        if row is None:
            raise ServiceException(Errors.NOT_FOUND)
        return row

    async def _lock(
        self, mapping: TradeOrderDO, *, include_refund: bool = True
    ) -> tuple[TradeState, TradeRefundDO | None]:
        pay = await self.pay_orders.get_order("TRADE", mapping.pay_order_id, lock=True)
        order = await self.orders.lock(mapping.pay_order_id)
        if order is None or order.id != mapping.id:
            raise ServiceException(Errors.FACT_MISMATCH)
        check_payment(order, pay)
        latest = await self.refunds.latest(order.id) if include_refund else None
        return TradeState(
            order, Payment.from_order(pay), latest.state if latest is not None else None
        ), latest

    @override
    async def create(self, req: CreateOrderReqVO) -> CreateOrderRespVO:
        actor = self._member()
        async with self._transaction():
            try:
                pay = await self.pay_orders.lock_business("TRADE", req.request_key)
            except ServiceException as exc:
                if exc.error_code == PayErrors.NOT_FOUND:
                    raise ServiceException(Errors.NOT_FOUND) from exc
                raise
            if pay is not None:
                row = await self.orders.lock(pay.order_id)
                if row is None:
                    raise ServiceException(Errors.FACT_MISMATCH)
                check_payment(row, pay)
                create_step(actor, req, existing=row)
                return created(row)
            if await self.orders.by_number(req.request_key) is not None:
                raise ServiceException(Errors.FACT_MISMATCH)
            step = create_step(actor, req, existing=None)
            try:
                stock = await self.stock.reserve(
                    int(req.spu_id),
                    int(req.sku_id),
                    req.spu_version,
                    req.expected_unit_price_fen,
                    req.quantity,
                    req.fulfillment_type,
                )
            except ServiceException as exc:
                if exc.error_code in (
                    ProductErrors.NOT_FOUND,
                    ProductErrors.VERSION_CONFLICT,
                    ProductErrors.STATE_INVALID,
                ):
                    raise ServiceException(Errors.PRODUCT_UNAVAILABLE) from exc
                raise
            pay = await self.pay_orders.create_order(
                "TRADE",
                req.request_key,
                actor.identifier,
                "商城订单" + req.request_key,
                stock.amount_fen,
                "CNY",
            )
            at = now_utc()
            receiver = req.receiver
            order = TradeOrderDO(
                **stock.model_dump(by_alias=False),
                order_no=req.request_key,
                member_id=actor.identifier,
                pay_order_id=pay.order_id,
                currency="CNY",
                state=step.state,
                version=1,
                expires_at=pay.expires_at,
                next_check_at=at + timedelta(minutes=RECONCILE_INTERVAL_MINUTES),
                delivery_target=req.delivery_target,
                receiver_name=receiver.name if receiver is not None else None,
                receiver_mobile=receiver.mobile if receiver is not None else None,
                receiver_address=receiver.full_address if receiver is not None else None,
            )
            check_payment(order, pay)
            await self.orders.insert(order)
            await self.logs.insert(
                TradeOrderLogDO(
                    order_id=order.id,
                    order_version=1,
                    action="CREATE",
                    from_state=None,
                    to_state=order.state,
                    actor_type=actor.actor,
                    actor_id=actor.identifier,
                    occurred_at=at,
                )
            )
            return created(order)

    async def _replayed(
        self, order: TradeOrderDO, req: OrderActionReqVO, actor: Operator, action: str
    ) -> bool:
        # 只认可仍可从该版本日志和当前字段精确还原的登记，不用当前状态猜测原请求。
        if req.version == order.version:
            return False
        if req.version + 1 == order.version:
            log = await self.logs.at_version(order.id, order.version)
            if log is not None and (log.action, log.actor_type, log.actor_id, log.to_state) == (
                action,
                actor.actor,
                actor.identifier,
                order.state,
            ):
                if isinstance(req, ShipOrderReqVO) and (req.carrier, req.tracking_no) == (
                    order.carrier,
                    order.tracking_no,
                ):
                    return True
                if isinstance(req, CompleteOrderReqVO) and (
                    req.delivery_ref,
                    req.delivery_note,
                ) == (order.delivery_ref, order.delivery_note):
                    return True
                if isinstance(req, ReleaseOrderReqVO) and log.reason == req.reason:
                    return True
                if action in ("CLAIM", "RECEIVE"):
                    return True
        raise ServiceException(Errors.VERSION_CONFLICT)

    @override
    async def fulfill(self, req: OrderActionReqVO) -> tuple[AdminOrderDetailRespVO, bool]:
        action = fulfillment_action(req)
        reader = await self._admin(Perm.ORDER_READ)
        mapping = await self._mapping(int(req.id), reader)
        handover = False
        async with self._transaction():
            state, _ = await self._lock(mapping)
            order = state.order
            required = required_permissions(order, action)
            actor = await self._admin(required)
            if (
                isinstance(req, ReleaseOrderReqVO)
                and req.version + 2 == order.version
                and order.claimed_by == actor.identifier
                and order.state == "FULFILLING"
            ):
                # 交接回包丢失时必须同时证明原解除和接手两步，不会再解除现领取人。
                await self.query.admin(
                    (Perm.ORDER_HANDOVER, Perm.ORDER_CLAIM, fulfillment_permission(order))
                )
                previous = await self.logs.at_version(order.id, req.version)
                release = await self.logs.at_version(order.id, req.version + 1)
                claim = await self.logs.at_version(order.id, order.version)
                if (
                    previous is None
                    or previous.action != "CLAIM"
                    or previous.actor_type != "ADMIN"
                    or previous.actor_id in (None, actor.identifier)
                    or release is None
                    or claim is None
                    or release.actor_id != actor.identifier
                    or claim.actor_id != actor.identifier
                    or release.reason != req.reason
                    or (release.action, claim.action) != ("RELEASE", "CLAIM")
                ):
                    raise ServiceException(Errors.VERSION_CONFLICT)
                handover = True
            elif not await self._replayed(order, req, actor, action):
                handover = (
                    action == "RELEASE"
                    and order.state == "FULFILLING"
                    and order.claimed_by != actor.identifier
                )
                if handover:
                    actor = await self._admin(
                        (
                            *required,
                            Perm.ORDER_HANDOVER,
                            Perm.ORDER_CLAIM,
                            fulfillment_permission(order),
                        )
                    )
                step = state.fulfill(req, actor)
                at = now_utc()
                values: dict[str, object]
                if isinstance(req, ReleaseOrderReqVO):
                    values = dict(claimed_by=None, claimed_at=None, reason=req.reason)
                elif isinstance(req, ShipOrderReqVO):
                    days = await self.query.days("trade.auto_receive_days")
                    values = dict(
                        carrier=req.carrier,
                        tracking_no=req.tracking_no,
                        shipped_at=at,
                        auto_receive_at=at + timedelta(days=days),
                        next_check_at=at + timedelta(days=1),
                    )
                elif isinstance(req, CompleteOrderReqVO):
                    values = dict(
                        delivery_ref=req.delivery_ref,
                        delivery_note=req.delivery_note,
                        completed_at=at,
                    )
                else:
                    values = dict(claimed_by=actor.identifier, claimed_at=at)
                await advance(
                    self.orders, self.logs, order, actor, action, step.state, at, **values
                )
                if handover:
                    # 两条日志随同一次提交生效，外部永远看不到中间的待领取状态。
                    claim = order_step(step.state, "CLAIM", actor.actor)
                    await advance(
                        self.orders,
                        self.logs,
                        order,
                        actor,
                        "CLAIM",
                        claim.state,
                        at,
                        claimed_by=actor.identifier,
                        claimed_at=at,
                    )
                if step.stock == "consume":
                    await self.stock.consume(order.spu_id, order.sku_id, order.quantity)
        return await self.query.order(mapping.id), handover

    async def _release_closed(self, state: TradeState, actor: Operator) -> None:
        order = state.order
        step = state.cancel(actor)
        at = state.payment.closed_at
        await advance(
            self.orders,
            self.logs,
            order,
            actor,
            "CANCEL",
            step.state,
            at,
            cancelled_at=at,
            next_check_at=None,
        )
        await self.stock.release(order.spu_id, order.sku_id, order.quantity)

    async def _cancel(self, req: CancelOrderReqVO, actor: Operator) -> int:
        mapping = await self._mapping(int(req.id), actor)
        async with self._transaction():
            state, _ = await self._lock(mapping, include_refund=False)
            require_version(state.order.version, req.version)
            state.request_close(actor, req)
        # 渠道核对不持交易锁。关闭中、付款胜出或复核时，库存留在原处。
        await self.pay_orders.close_order("TRADE", mapping.pay_order_id, req.pay_version)
        async with self._transaction():
            state, _ = await self._lock(mapping, include_refund=False)
            if (
                state.order.state == "WAIT_PAY"
                and state.payment.state == "CLOSED"
                and not state.payment.review_required
            ):
                require_version(state.order.version, req.version)
                await self._release_closed(state, actor)
        return mapping.id

    @override
    async def cancel(self, req: CancelOrderReqVO) -> AdminOrderDetailRespVO:
        identifier = await self._cancel(req, await self._admin(Perm.CANCEL))
        return await self.query.order(identifier)

    @override
    async def member_cancel(self, req: CancelOrderReqVO) -> MemberOrderDetailRespVO:
        identifier = await self._cancel(req, self._member())
        return await self.query.member_order(identifier)

    async def _receive(
        self,
        state: TradeState,
        actor: Operator,
        req: OrderActionReqVO | None,
        at: datetime,
        days: int,
    ) -> None:
        step = state.receive(actor, at, req, auto_receive_days=days)
        await advance(
            self.orders,
            self.logs,
            state.order,
            actor,
            "AUTO_RECEIVE" if req is None else "RECEIVE",
            step.state,
            at,
            completed_at=at,
            auto_receive_at=state.receive_deadline(days),
            next_check_at=None,
        )

    @override
    async def receive(self, req: OrderActionReqVO) -> MemberOrderDetailRespVO:
        actor = self._member()
        mapping = await self._mapping(int(req.id), actor)
        async with self._transaction():
            state, _ = await self._lock(mapping)
            if not await self._replayed(state.order, req, actor, "RECEIVE"):
                days = await self.query.days("trade.auto_receive_days")
                await self._receive(state, actor, req, now_utc(), days)
        return await self.query.member_order(mapping.id)

    async def _apply(
        self, req: ApplyRefundReqVO, actor: Operator, mapping: TradeOrderDO
    ) -> ApplyRefundRespVO:
        async with self._transaction():
            state, _ = await self._lock(mapping)
            order = state.order
            existing = await self.refunds.by_number(req.apply_key)
            if existing is not None:
                log = await self.logs.action(existing.order_id, "APPLY", existing.id)
                if log is None:
                    raise ServiceException(Errors.FACT_MISMATCH)
                state.apply(actor, now_utc(), req, self_refund_days=None, existing=(existing, log))
                row = existing
            else:
                days = (
                    await self.query.days("trade.self_refund_days")
                    if order.state == "COMPLETED"
                    else None
                )
                at = now_utc()
                initial = state.apply(actor, at, req, self_refund_days=days, existing=None)
                row = await self.refunds.insert(
                    TradeRefundDO(
                        order_id=order.id,
                        biz_refund_no=req.apply_key,
                        amount_fen=order.amount_fen,
                        request_reason=req.reason,
                        state=initial,
                        version=1,
                    )
                )
                await advance(
                    self.orders, self.logs, order, actor, "APPLY", order.state, at, refund_id=row.id
                )
            return ApplyRefundRespVO(
                id=str(row.id),
                state=row.state,
                refundVersion=row.version,
                orderVersion=order.version,
            )

    @override
    async def apply(self, req: ApplyRefundReqVO) -> ApplyRefundRespVO:
        actor = self._member()
        mapping = await self._mapping(int(req.order_id), actor)
        try:
            return await self._apply(req, actor, mapping)
        except DatabaseException as exc:
            if exc.error_code != DatabaseErrorCodes.UNIQUE_VIOLATION:
                raise
            # 同单已由主单锁串行，跨订单并发争用全局申请键时仅复核归属。
            async with self._transaction():
                row = await self.refunds.by_number(req.apply_key)
                if row is None:
                    raise
                log = await self.logs.action(row.order_id, "APPLY", row.id)
                if log is None:
                    raise ServiceException(Errors.FACT_MISMATCH) from exc
                check_application(mapping, row, log, req)
                raise

    async def _refund_order(self, identifier: int) -> tuple[TradeRefundDO, TradeOrderDO]:
        mapping = await self.refunds.with_order(identifier)
        if mapping is None:
            raise ServiceException(Errors.NOT_FOUND)
        return mapping

    @override
    async def review(self, req: ReviewRefundReqVO) -> RefundDetailRespVO:
        decision = req.root
        approve = isinstance(decision, ApproveRefundReqVO)
        actor = await self._admin(Perm.PAYOUT if approve else Perm.REVIEW)
        identifier = int(decision.id)
        _, mapping = await self._refund_order(identifier)
        async with self._transaction():
            state, row = await self._lock(mapping)
            order = state.order
            require_version(order.version, decision.order_version)
            if row is None or row.id != identifier:
                raise ServiceException(Errors.REFUND_STATE_INVALID)
            # PAID 日志与通知 DONE 同事务。支付在准备、发送前还会分别核对原通知。
            paid = await self.logs.action(order.id, "PAID")
            target = state.review(
                actor,
                row,
                decision,
                paid_notice_done=paid is not None and paid.occurred_at == order.paid_at,
            )
            at = now_utc()
            evidence = decision.evidence_ref if approve else None
            changed(
                await self.refunds.change(
                    row,
                    target,
                    reviewer_id=actor.identifier,
                    reviewed_at=at,
                    review_note=decision.review_note,
                    evidence_ref=evidence,
                    reason_code=decision.reason_code if approve else None,
                    approved_pay_version=decision.pay_version if approve else None,
                )
            )
            await advance(
                self.orders,
                self.logs,
                order,
                actor,
                decision.decision,
                order.state,
                at,
                refund_id=identifier,
                reason=evidence,
            )
            key, amount = row.biz_refund_no, row.amount_fen
        if approve:
            # 仅首次审批成功的请求走到此处。通知可能先于回包到达，不回写支付返回值。
            await self.pay_refunds.create_refund(
                "TRADE",
                mapping.pay_order_id,
                key,
                amount,
                decision.reason_code,
                decision.pay_version,
            )
        return await self.query.refund(identifier)

    @override
    async def payout(self, req: ResumeRefundReqVO) -> RefundDetailRespVO:
        retry = isinstance(req, RetryRefundReqVO)
        actor = await self._admin(Perm.RETRY if retry else Perm.PAYOUT)
        identifier = int(req.id)
        original, mapping = await self._refund_order(identifier)
        pay = await self.pay_refunds.get_by_business("TRADE", original.biz_refund_no)
        async with self._transaction():
            state, row = await self._lock(mapping)
            if row is None or row.id != identifier:
                raise ServiceException(Errors.REFUND_STATE_INVALID)
            if row.biz_refund_no != original.biz_refund_no:
                raise ServiceException(Errors.FACT_MISMATCH)
            approval = await self.logs.action(mapping.id, "APPROVE", identifier)
            state.payout(actor, row, req, pay, approval=approval)
            key, amount = row.biz_refund_no, row.amount_fen
            reason, version = row.reason_code, row.approved_pay_version
        if retry:
            await self.pay_refunds.retry_refund("TRADE", pay.id, req.pay_refund_version)
        elif pay is None:
            # 查空不排除并发首次建退。支付按原号串行复核，通知可先于本次回包提交。
            await self.pay_refunds.create_refund(
                "TRADE", mapping.pay_order_id, key, amount, reason, version
            )
        return await self.query.refund(identifier)

    @override
    async def sweep(self, capability: str) -> tuple[int, list[int]]:
        workload = self.security.current_workload()
        if (
            capability not in (ORDER_RECEIVE, ORDER_RECONCILE)
            or workload is None
            or workload.audience != "module_trade"
            or workload.capabilities != {capability}
        ):
            raise SecurityException(SecurityErrorCodes.DENIED)
        actor = Operator("JOB", None, frozenset(), capability)
        cutoff = None
        at = now_utc()
        if capability == ORDER_RECEIVE:
            cutoff = at - timedelta(days=await self.query.days("trade.auto_receive_days"))
        batch = await self.orders.due(at, cutoff)
        failures = []
        for item in batch:
            try:
                async with self._job_transaction():
                    await self._check(item, actor)
            except ServiceException as exc:
                if exc.error_code not in (
                    Errors.FACT_MISMATCH,
                    Errors.ORDER_STATE_INVALID,
                    Errors.VERSION_CONFLICT,
                    PayErrors.NOT_FOUND,
                    PayErrors.FACT_MISMATCH,
                    ProductErrors.NOT_FOUND,
                    ProductErrors.STATE_INVALID,
                    ProductErrors.VERSION_CONFLICT,
                ):
                    raise
                # 业务异常已退出原事务，另起短事务。条件更新为零表示新版本或新游标已接管。
                async with self._job_transaction():
                    await self._defer(item, actor)
                failures.append(exc.error_code.code)
        return len(batch), failures

    @asynccontextmanager
    async def _job_transaction(self) -> AsyncIterator[None]:
        try:
            async with self._transaction():
                yield
        except (ServiceException, DatabaseException, ExceptionGroup) as exc:
            # 受管事务在业务异常退出时回滚。回滚或提交异常可能挂在原异常的上下文中。
            outcome = database_outcome(iter_transaction_errors(exc))
            if outcome in (TransactionOutcome.COMMITTED, TransactionOutcome.UNKNOWN) or (
                isinstance(exc, ServiceException)
                and exc.error_code in (Errors.RESULT_UNKNOWN, PayErrors.RESULT_UNKNOWN)
            ):
                raise JobResultUnknown() from exc
            raise

    async def _defer(self, item: TradeOrderDO, actor: Operator) -> None:
        at = now_utc()
        if actor.capability == ORDER_RECEIVE:
            days = await self.query.days("trade.auto_receive_days")
            await self.orders.change(
                item,
                next_check_at=at.replace(minute=0, second=0) + timedelta(hours=1),
                auto_receive_at=item.shipped_at + timedelta(days=days),
            )
        else:
            await self.orders.change(
                item, next_check_at=at + timedelta(minutes=RECONCILE_INTERVAL_MINUTES)
            )

    async def _check(self, item: TradeOrderDO, actor: Operator) -> None:
        receive = actor.capability == ORDER_RECEIVE
        state, _ = await self._lock(item, include_refund=receive)
        order = state.order
        if (item.state, item.version, item.next_check_at) != (
            order.state,
            order.version,
            order.next_check_at,
        ):
            return
        at = now_utc()
        if receive:
            days = await self.query.days("trade.auto_receive_days")
            deadline = state.receive_deadline(days)
            if state.unfrozen and state.due_to_receive(at, days):
                await self._receive(state, actor, None, at, days)
                return
            next_at = at.replace(minute=0, second=0) + timedelta(hours=1)
            # 保存本轮核对的在途期限。连续延长再缩短也按最新期限选单，冻结单不反复挤占提前批次。
            if (deadline, next_at) != (order.auto_receive_at, order.next_check_at):
                changed(
                    await self.orders.change(order, next_check_at=next_at, auto_receive_at=deadline)
                )
            return
        pay = state.payment
        if pay.state == "CLOSED" and not pay.has_applied_receipt and not pay.review_required:
            await self._release_closed(state, actor)
            return
        next_at = at + timedelta(minutes=RECONCILE_INTERVAL_MINUTES)
        if next_at != order.next_check_at:
            changed(await self.orders.change(order, next_check_at=next_at))
