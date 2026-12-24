from __future__ import annotations

from contextvars import ContextVar
from datetime import datetime
from typing import Protocol, runtime_checkable

from framework.common.exception import ServiceException
from framework.common.page import PageQuery, PageResult
from framework.starter_database.public import SessionProvider
from framework.starter_security.public import (
    SecurityContext,
    SecurityService,
)
from module_pay.channel.contract import Binding, PayChannel, PaymentRequest, RefundRequest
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
from module_pay.definitions.enums.product_enum import Product


@runtime_checkable
class PayLedgerService(Protocol):
    claim: ContextVar[tuple[int, int, str] | None]

    def require_no_transaction(self) -> None: ...

    def owns(
        self, row: PayAttemptDO | PayRefundDO, expected: tuple[int, int, str] | None
    ) -> bool: ...

    db: SessionProvider
    settings: PaySettings
    security: SecurityContext
    auth: SecurityService
    drivers: list[PayChannel]
    apps: PayAppMapper
    channels: PayChannelMapper
    orders: PayOrderMapper
    attempts: PayAttemptMapper
    receipts: PayReceiptMapper
    refunds: PayRefundMapper
    demos: PayDemoOrderMapper
    notices: PayNoticeMapper
    logs: PayNoticeLogMapper

    @staticmethod
    def now() -> datetime: ...

    @staticmethod
    def require[T](record: T | None) -> T: ...

    @staticmethod
    def version(actual: int, expected: int) -> None: ...

    def account(self, domain: str) -> str: ...

    async def admin(self, *permissions: str) -> str: ...

    def workload(self, capability: str) -> None: ...

    def mock_enabled(self) -> bool: ...

    def driver(self, product: Product) -> PayChannel: ...

    @staticmethod
    def unsent_code(
        product: Product, error: ServiceException | TimeoutError | None
    ) -> str | None: ...

    async def record_unsent(
        self,
        order_id: int,
        request: PaymentRequest | RefundRequest,
        claim: tuple[int, int, str],
        code: str,
    ) -> None: ...

    def credentials(self) -> list[Credential]: ...

    def credential(self, product: Product, ref: str) -> Credential: ...

    def valid(self, channel: PayChannelDO) -> bool: ...

    async def missing_reference(
        self, order: PayOrderDO, attempt: PayAttemptDO, receipt: PayReceiptDO | None
    ) -> bool: ...

    async def binding(self, channel_id: int, app_id: int, *, lock: bool = False) -> Binding: ...

    async def payment(self, order: PayOrderDO, attempt: PayAttemptDO) -> PaymentRequest: ...

    async def refund_request(
        self, order: PayOrderDO, attempt: PayAttemptDO, receipt: PayReceiptDO, refund: PayRefundDO
    ) -> RefundRequest: ...

    async def order(
        self, order_id: int, *, member_id: int | None = None, lock: bool = False
    ) -> PayOrderDO: ...

    async def last(self, order: PayOrderDO, *, lock: bool = False) -> PayAttemptDO | None: ...

    async def paid(
        self, order: PayOrderDO, *, lock: bool = False
    ) -> tuple[PayAttemptDO, PayReceiptDO]: ...

    async def snapshots(
        self, identifiers: list[int], *, member_id: int | None
    ) -> dict[int, tuple[PayOrderDO, PayAttemptDO | None, Product | None, int | None]]: ...

    async def refund_for(self, order: PayOrderDO) -> PayRefundDO | None: ...

    async def refund_order_id(self, refund: PayRefundDO) -> int: ...

    @staticmethod
    def check_demo(order: PayOrderDO, demo: PayDemoOrderDO) -> None: ...

    async def review(self, order: PayOrderDO) -> None: ...

    async def change_order(self, order: PayOrderDO, **values: object) -> None: ...

    async def change_task(
        self,
        row: PayAttemptDO | PayRefundDO,
        *,
        checked_at: datetime | None = None,
        **values: object,
    ) -> None: ...

    async def claim_send(self, row: PayAttemptDO | PayRefundDO) -> tuple[int, int, str]: ...

    async def claim_query(self, task: PayAttemptDO | PayRefundDO, *, manual: bool) -> bool: ...

    async def suspend_review(self, task: PayAttemptDO | PayRefundDO) -> None: ...

    def next_check(self, count: int) -> datetime: ...

    async def page(
        self, mapper: PayMapper, req: PageQuery, *filters, period=None, where=()
    ) -> PageResult: ...
