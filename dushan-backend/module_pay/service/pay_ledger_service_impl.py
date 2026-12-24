from __future__ import annotations

import secrets
from contextvars import ContextVar
from datetime import UTC, datetime, timedelta
from typing import override

from loguru import logger
from sqlalchemy import and_, select
from sqlalchemy.orm import aliased

from framework.common.exception import ServiceException
from framework.common.page import PageQuery, PageResult
from framework.starter_database.exception.transaction_outcome import TransactionOutcome
from framework.starter_database.public import DatabaseErrorCodes, DatabaseException, SessionProvider
from framework.starter_di.public import Inject, service
from framework.starter_security.bizlog.transaction_errors import (
    database_outcome,
    iter_transaction_errors,
)
from framework.starter_security.public import (
    SecurityContext,
    SecurityErrorCodes,
    SecurityException,
    SecurityRealm,
    SecurityService,
)
from module_pay.channel.contract import Binding, PayChannel, PaymentRequest, RefundRequest
from module_pay.config.alipay_settings import AlipaySettings
from module_pay.config.pay_settings import Credential, PaySettings
from module_pay.dal.dataobject.pay_attempt_do import PayAttemptDO
from module_pay.dal.dataobject.pay_channel_do import PayChannelDO
from module_pay.dal.dataobject.pay_demo_order_do import PayDemoOrderDO
from module_pay.dal.dataobject.pay_order_do import PayOrderDO
from module_pay.dal.dataobject.pay_receipt_do import PayReceiptDO
from module_pay.dal.dataobject.pay_refund_do import PayRefundDO
from module_pay.dal.mapper.pay_app_mapper import PayAppMapper
from module_pay.dal.mapper.pay_attempt_mapper import PayAttemptMapper
from module_pay.dal.mapper.pay_channel_mapper import PayChannelMapper
from module_pay.dal.mapper.pay_demo_order_mapper import PayDemoOrderMapper
from module_pay.dal.mapper.pay_mapper import PayMapper
from module_pay.dal.mapper.pay_notice_log_mapper import PayNoticeLogMapper
from module_pay.dal.mapper.pay_notice_mapper import PayNoticeMapper
from module_pay.dal.mapper.pay_order_mapper import PayOrderMapper
from module_pay.dal.mapper.pay_receipt_mapper import PayReceiptMapper
from module_pay.dal.mapper.pay_refund_mapper import PayRefundMapper
from module_pay.definitions.constants.error_code_constants import ErrorCodeConstants as Errors
from module_pay.definitions.constants.pay_types import APP_CODES
from module_pay.definitions.enums.product_enum import Product
from module_pay.service.pay_ledger_service import PayLedgerService


@service(interface=PayLedgerService)
class PayLedgerServiceImpl(PayLedgerService):
    """交易共享的归属核对、主库读取和条件写入。锁定操作由上层持有事务。"""

    # 发送及查证共用领取凭据，独立回调无需领取。
    claim: ContextVar[tuple[int, int, str] | None] = ContextVar("pay_claim", default=None)

    @override
    def require_no_transaction(self) -> None:
        # 外调前必须已有独立提交的本地记录，禁止调用方回滚已发送的原号。
        if self.db.in_transaction():
            raise DatabaseException(error_code=DatabaseErrorCodes.OPERATION_FORBIDDEN)

    @override
    def owns(self, row: PayAttemptDO | PayRefundDO, expected: tuple[int, int, str] | None) -> bool:
        if row.lease_token is not None and row.lease_until <= self.now():
            return False
        return expected is None or (row.id, row.version, row.lease_token) == expected

    db: SessionProvider = Inject()
    settings: PaySettings = Inject()
    security: SecurityContext = Inject()
    auth: SecurityService = Inject()
    drivers: list[PayChannel] = Inject()
    apps: PayAppMapper = Inject()
    channels: PayChannelMapper = Inject()
    orders: PayOrderMapper = Inject()
    attempts: PayAttemptMapper = Inject()
    receipts: PayReceiptMapper = Inject()
    refunds: PayRefundMapper = Inject()
    demos: PayDemoOrderMapper = Inject()
    notices: PayNoticeMapper = Inject()
    logs: PayNoticeLogMapper = Inject()

    @override
    @staticmethod
    def now() -> datetime:
        # 各库共同的秒精度，确保回读后仍可比对同一笔事实。
        return datetime.now(UTC).replace(tzinfo=None, microsecond=0)

    @override
    @staticmethod
    def require[T](record: T | None) -> T:
        if record is None:
            raise ServiceException(Errors.NOT_FOUND)
        return record

    @override
    @staticmethod
    def version(actual: int, expected: int) -> None:
        if actual != expected:
            raise ServiceException(Errors.VERSION_CONFLICT)

    @override
    def account(self, domain: str) -> str:
        user = self.security.require()
        if user.realm != SecurityRealm.ACCOUNT or user.domain != domain:
            raise SecurityException(SecurityErrorCodes.INVALID)
        return user.account_id

    @override
    async def admin(self, *permissions: str) -> str:
        account = self.account("admin")
        if not await self.auth.has_permissions(*permissions):
            raise SecurityException(SecurityErrorCodes.DENIED)
        return account

    @override
    def workload(self, capability: str) -> None:
        identity = self.security.current_workload()
        if (
            identity is None
            or identity.audience != "module_pay"
            or identity.capabilities != {capability}
        ):
            raise SecurityException(SecurityErrorCodes.DENIED)

    @override
    def mock_enabled(self) -> bool:
        return self.settings.mode in ("dev", "test") and self.settings.mock_enabled

    @override
    def driver(self, product: Product) -> PayChannel:
        if product == Product.MOCK and not self.mock_enabled():
            raise ServiceException(Errors.ENVIRONMENT_DENIED)
        matches = [driver for driver in self.drivers if driver.product == product]
        if len(matches) != 1:
            raise ServiceException(Errors.CHANNEL_UNAVAILABLE)
        return matches[0]

    @override
    @staticmethod
    def unsent_code(product: Product, error: ServiceException | TimeoutError | None) -> str | None:
        # 两个真实渠道写出后返回 UNKNOWN。模拟存储异常和裸超时都不能证明未写入。
        if product not in (Product.WX_NATIVE, Product.ALI_PC) or not isinstance(
            error, ServiceException
        ):
            return None
        codes = {
            Errors.PROVIDER_UNAVAILABLE: "PROVIDER_UNAVAILABLE",
            Errors.PROTOCOL_INVALID: "PROTOCOL_INVALID",
            Errors.ORDER_EXPIRED: "ORDER_EXPIRED",
            Errors.BINDING_INVALID: "BINDING_INVALID",
            Errors.ENVIRONMENT_DENIED: "ENVIRONMENT_DENIED",
            Errors.CHANNEL_UNAVAILABLE: "CHANNEL_UNAVAILABLE",
        }
        if error.error_code in codes:
            return codes[error.error_code]
        return None

    @override
    async def record_unsent(
        self,
        order_id: int,
        request: PaymentRequest | RefundRequest,
        claim: tuple[int, int, str],
        code: str,
    ) -> None:
        # 渠道已证明未写出。只有本地事务也确定未生效，才重新锁定原占用补写一次。
        for retry in (False, True):
            try:
                async with self.db.transaction():
                    order = await self.order(order_id, lock=True)
                    if isinstance(request, RefundRequest):
                        if order.state != "REFUNDING":
                            return
                        _, receipt = await self.paid(order, lock=True)
                        row = self.require(await self.refunds.by_id(claim[0], lock=True))
                        if (
                            row.receipt_id != receipt.id
                            or row.out_refund_no != request.out_refund_no
                        ):
                            return
                    else:
                        if order.state not in ("OPEN", "CLOSING") or order.review_code is not None:
                            return
                        row = self.require(await self.attempts.by_id(claim[0], lock=True))
                        if row.order_id != order.id or row.out_trade_no != request.out_trade_no:
                            return
                    if row.state != "SENDING" or not self.owns(row, claim):
                        return
                    await self.change_task(row, state="FAILED", last_code=code, next_check_at=None)
                    if isinstance(request, RefundRequest):
                        await self.change_order(order, state="PAID")
                    elif order.state == "CLOSING":
                        await self.change_order(order, state="CLOSED", closed_at=self.now())
                return
            except DatabaseException as exc:
                if retry or database_outcome(iter_transaction_errors(exc)) not in (
                    TransactionOutcome.NOT_EXECUTED,
                    TransactionOutcome.ROLLED_BACK,
                ):
                    raise

    @override
    def credentials(self) -> list[Credential]:
        return [
            item
            for item in self.settings.credentials
            if not (isinstance(item, AlipaySettings) and item.sandbox)
            and (item.product != Product.MOCK or self.mock_enabled())
        ]

    @override
    def credential(self, product: Product, ref: str) -> Credential:
        self.driver(product)
        for item in self.credentials():
            if (item.product, item.credential_ref) == (product, ref):
                return item
        raise ServiceException(Errors.BINDING_INVALID)

    @override
    def valid(self, channel: PayChannelDO) -> bool:
        return (
            any(
                (item.product, item.credential_ref, item.merchant_no, item.gateway_app_id)
                == (
                    channel.product,
                    channel.credential_ref,
                    channel.merchant_no,
                    channel.gateway_app_id,
                )
                for item in self.credentials()
            )
            and sum(driver.product == channel.product for driver in self.drivers) == 1
        )

    @override
    async def binding(self, channel_id: int, app_id: int, *, lock: bool = False) -> Binding:
        channel = self.require(await self.channels.by_id(channel_id, lock=lock))
        app = self.require(await self.apps.by_id(app_id))
        if app.app_code not in APP_CODES or channel.app_id != app_id or not self.valid(channel):
            raise ServiceException(Errors.BINDING_INVALID)
        return self._binding(channel)

    @staticmethod
    def _binding(channel: PayChannelDO) -> Binding:
        return Binding(
            channel_id=channel.id,
            app_id=channel.app_id,
            product=channel.product,
            merchant_no=channel.merchant_no,
            gateway_app_id=channel.gateway_app_id,
            credential_ref=channel.credential_ref,
        )

    @override
    async def missing_reference(
        self, order: PayOrderDO, attempt: PayAttemptDO, receipt: PayReceiptDO | None
    ) -> bool:
        # 绑定失败后锁定重核。查单还没有实收，查退须再核原流水的收款主体。
        channel = self.require(await self.channels.by_id(attempt.channel_id, lock=True))
        app = self.require(await self.apps.by_id(order.app_id))
        if channel.app_id != app.id or app.app_code not in APP_CODES:
            return False
        if sum(driver.product == channel.product for driver in self.drivers) != 1:
            return False
        same_identity = False
        for item in self.settings.credentials:
            if item.credential_ref == channel.credential_ref:
                return False
            if item.product == channel.product:
                if (item.merchant_no, item.gateway_app_id) != (
                    channel.merchant_no,
                    channel.gateway_app_id,
                ):
                    return False
                same_identity = True
        if receipt is None:
            return True
        return same_identity and (receipt.provider, receipt.merchant_no) == (
            self._binding(channel).provider,
            channel.merchant_no,
        )

    @override
    async def payment(self, order: PayOrderDO, attempt: PayAttemptDO) -> PaymentRequest:
        if attempt.order_id != order.id:
            raise ServiceException(Errors.FACT_MISMATCH)
        return PaymentRequest(
            binding=await self.binding(attempt.channel_id, order.app_id),
            attempt_id=attempt.id,
            out_trade_no=attempt.out_trade_no,
            subject=order.subject,
            amount_fen=order.amount_fen,
            currency=order.currency,
            expires_at=attempt.expires_at,
        )

    @override
    async def refund_request(
        self, order: PayOrderDO, attempt: PayAttemptDO, receipt: PayReceiptDO, refund: PayRefundDO
    ) -> RefundRequest:
        payment = await self.payment(order, attempt)
        if (
            refund.app_id != order.app_id
            or refund.receipt_id != receipt.id
            or refund.amount_fen != receipt.amount_fen
            or receipt.provider != payment.binding.provider
            or receipt.merchant_no != payment.binding.merchant_no
        ):
            raise ServiceException(Errors.FACT_MISMATCH)
        return RefundRequest(
            payment=payment,
            trade_no=receipt.trade_no,
            out_refund_no=refund.out_refund_no,
            amount_fen=refund.amount_fen,
        )

    @override
    async def order(
        self, order_id: int, *, member_id: int | None = None, lock: bool = False
    ) -> PayOrderDO:
        if member_id is not None:
            return self.require(await self.orders.by_member(order_id, member_id, lock=lock))
        return self.require(await self.orders.by_id(order_id, lock=lock))

    @override
    async def last(self, order: PayOrderDO, *, lock: bool = False) -> PayAttemptDO | None:
        if not order.attempt_count:
            return None
        return self.require(
            await self.attempts.by_sequence(order.id, order.attempt_count, lock=lock)
        )

    @override
    async def paid(
        self, order: PayOrderDO, *, lock: bool = False
    ) -> tuple[PayAttemptDO, PayReceiptDO]:
        if order.paid_seq is None:
            raise ServiceException(Errors.NOT_REFUNDABLE)
        attempt = self.require(await self.attempts.by_sequence(order.id, order.paid_seq, lock=lock))
        receipt = self.require(
            await self.receipts.find(
                PayReceiptDO.attempt_id == attempt.id,
                PayReceiptDO.disposition == "APPLIED",
                lock=lock,
            )
        )
        if (
            attempt.state != "PAID"
            or receipt.amount_fen != order.amount_fen
            or receipt.currency != order.currency
            or receipt.paid_at != order.paid_at
        ):
            raise ServiceException(Errors.FACT_MISMATCH)
        return attempt, receipt

    @override
    async def snapshots(
        self, identifiers: list[int], *, member_id: int | None
    ) -> dict[int, tuple[PayOrderDO, PayAttemptDO | None, Product | None, int | None]]:
        # 会员与员工共用同一主库投影，退款只沿 paid_seq 指向的已入账实收关联。
        paid = aliased(PayAttemptDO)
        stmt = (
            select(PayOrderDO, PayAttemptDO, PayChannelDO, PayRefundDO.id)
            .outerjoin(
                PayAttemptDO,
                and_(
                    PayAttemptDO.order_id == PayOrderDO.id,
                    PayAttemptDO.seq_no == PayOrderDO.attempt_count,
                ),
            )
            .outerjoin(PayChannelDO, PayChannelDO.id == PayAttemptDO.channel_id)
            .outerjoin(
                paid, and_(paid.order_id == PayOrderDO.id, paid.seq_no == PayOrderDO.paid_seq)
            )
            .outerjoin(
                PayReceiptDO,
                and_(PayReceiptDO.attempt_id == paid.id, PayReceiptDO.disposition == "APPLIED"),
            )
            .outerjoin(
                PayRefundDO,
                and_(
                    PayRefundDO.receipt_id == PayReceiptDO.id,
                    PayRefundDO.app_id == PayOrderDO.app_id,
                ),
            )
            .where(PayOrderDO.id.in_(identifiers))
        )
        if member_id is not None:
            stmt = stmt.where(PayOrderDO.member_id == member_id)
        result = {}
        for order, attempt, channel, refund_id in await self.orders.read_from_primary(stmt):
            product = None
            if order.attempt_count:
                self.require(attempt)
                if self.require(channel).app_id != order.app_id or not self.valid(channel):
                    raise ServiceException(Errors.BINDING_INVALID)
                product = Product(channel.product)
            result[order.id] = (order, attempt, product, refund_id)
        return result

    @override
    async def refund_for(self, order: PayOrderDO) -> PayRefundDO | None:
        if order.paid_seq is None:
            return None
        _, receipt = await self.paid(order)
        return await self.refunds.by_receipt(receipt.id)

    @override
    async def refund_order_id(self, refund: PayRefundDO) -> int:
        receipt = self.require(await self.receipts.by_id(refund.receipt_id))
        return self.require(await self.attempts.by_id(receipt.attempt_id)).order_id

    @override
    @staticmethod
    def check_demo(order: PayOrderDO, demo: PayDemoOrderDO) -> None:
        if (order.id, order.member_id, order.subject, order.amount_fen, order.currency) != (
            demo.pay_order_id,
            demo.member_id,
            demo.title,
            demo.amount_fen,
            "CNY",
        ):
            raise ServiceException(Errors.DEMO_CONFLICT)

    @override
    async def review(self, order: PayOrderDO) -> None:
        if order.review_code is None:
            await self.change_order(order, review_code="FACT_MISMATCH")
            logger.warning("pay.order {} FACT_MISMATCH", order.id)

    @override
    async def change_order(self, order: PayOrderDO, **values: object) -> None:
        if not await self.orders.transition(order.id, order.version, order.state, values):
            self.require(await self.orders.by_id(order.id, lock=True))
            raise ServiceException(Errors.VERSION_CONFLICT)

    @override
    async def change_task(
        self,
        row: PayAttemptDO | PayRefundDO,
        *,
        checked_at: datetime | None = None,
        **values: object,
    ) -> None:
        mapper = self.attempts if isinstance(row, PayAttemptDO) else self.refunds
        if not await mapper.transition(
            row.id,
            row.version,
            row.state,
            values,
            token=row.lease_token,
            now=self.now() if checked_at is None else checked_at,
        ):
            self.require(await mapper.by_id(row.id, lock=True))
            raise ServiceException(Errors.VERSION_CONFLICT)

    @override
    async def claim_send(self, row: PayAttemptDO | PayRefundDO) -> tuple[int, int, str]:
        mapper = self.attempts if isinstance(row, PayAttemptDO) else self.refunds
        now = self.now()
        token = secrets.token_hex(16)
        version = row.version
        if not await mapper.claim_send(
            row.id,
            version,
            row.state,
            token=token,
            now=now,
            until=now + timedelta(seconds=self.settings.lease_seconds),
        ):
            self.require(await mapper.by_id(row.id, lock=True))
            raise ServiceException(Errors.VERSION_CONFLICT)
        return row.id, version + 1, token

    @override
    async def claim_query(self, task: PayAttemptDO | PayRefundDO, *, manual: bool) -> bool:
        mapper = self.attempts if isinstance(task, PayAttemptDO) else self.refunds
        now = self.now()
        if task.lease_token is not None and task.lease_until > now:
            return False
        if task.lease_token is None and task.state == "SENDING":
            if task.next_check_at > now:
                return False
            # 发送者已超时，只能在待核状态下按原号查询。
            await self.change_task(task, state="UNKNOWN", next_check_at=now)
            task = self.require(await mapper.by_id(task.id, lock=True))
        elif manual and task.lease_token is None and task.next_check_at > now:
            await self.change_task(task, next_check_at=now)
            task = self.require(await mapper.by_id(task.id, lock=True))
        if not await mapper.claim(
            task.id,
            task.version,
            task.state,
            token=secrets.token_hex(16),
            now=now,
            until=now + timedelta(seconds=self.settings.lease_seconds),
        ):
            self.require(await mapper.by_id(task.id, lock=True))
            return False
        return True

    @override
    async def suspend_review(self, task: PayAttemptDO | PayRefundDO) -> None:
        # 复核冻结自动处理。先按到期快照领取，避免过期租约一直占据首批。
        if await self.claim_query(task, manual=False):
            mapper = self.attempts if isinstance(task, PayAttemptDO) else self.refunds
            row = self.require(await mapper.by_id(task.id, lock=True))
            await self.change_task(row, next_check_at=None, last_code="FACT_MISMATCH")

    @override
    def next_check(self, count: int) -> datetime:
        minutes = self.settings.query_backoff_minutes
        if count >= len(minutes):
            logger.warning("pay.sync RESULT_UNKNOWN")
        return self.now() + timedelta(minutes=minutes[min(count, len(minutes) - 1)])

    @override
    async def page(
        self, mapper: PayMapper, req: PageQuery, *filters, period=None, where=()
    ) -> PageResult:
        row = mapper.model
        stmt = select(row).where(
            *(column == value for column, value in filters if value is not None)
        )
        stmt = stmt.where(*where)
        if period is not None:
            stmt = stmt.where(row.create_time.between(*period))
        stmt = stmt.order_by(row.create_time.desc(), row.id.desc())
        async with self.db.read_session(force_primary=True) as session:
            return await mapper.paginator.paginate_query(session, stmt, req)
