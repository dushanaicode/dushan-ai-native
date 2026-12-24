from typing import override

from framework.common.exception import ServiceException
from framework.starter_database.exception.transaction_outcome import TransactionOutcome
from framework.starter_database.public import DatabaseException
from framework.starter_di.public import Inject, service
from framework.starter_job.public import JobSettings
from framework.starter_security.bizlog.transaction_errors import (
    database_outcome,
    iter_transaction_errors,
)
from module_pay.config.pay_startup import PayStartup
from module_pay.controller.admin.app.vo.pay_app_page_req_vo import PayAppPageReqVO
from module_pay.controller.admin.app.vo.pay_app_resp_vo import PayAppRespVO
from module_pay.controller.admin.app.vo.pay_app_update_req_vo import PayAppUpdateReqVO
from module_pay.controller.admin.app.vo.pay_status_req_vo import PayStatusReqVO
from module_pay.controller.admin.channel.vo.pay_channel_create_req_vo import PayChannelCreateReqVO
from module_pay.controller.admin.channel.vo.pay_channel_page_req_vo import PayChannelPageReqVO
from module_pay.controller.admin.channel.vo.pay_channel_page_resp_vo import PayChannelPageRespVO
from module_pay.controller.admin.channel.vo.pay_channel_resp_vo import PayChannelRespVO
from module_pay.controller.admin.channel.vo.pay_channel_update_req_vo import PayChannelUpdateReqVO
from module_pay.controller.app.order.vo.pay_page_resp_vo import PayPageRespVO
from module_pay.dal.dataobject.pay_app_do import PayAppDO
from module_pay.dal.dataobject.pay_channel_do import PayChannelDO
from module_pay.definitions.constants.error_code_constants import ErrorCodeConstants as Errors
from module_pay.definitions.constants.pay_types import APP_CODES
from module_pay.definitions.enums.product_enum import Product
from module_pay.service.pay_config_service import PayConfigService
from module_pay.service.pay_ledger_service import PayLedgerService
from module_pay.spi.notice.pay_notice_handler import PayNoticeHandler


@service(interface=PayConfigService)
class PayConfigServiceImpl(PayConfigService):
    ledger: PayLedgerService = Inject()
    handlers: list[PayNoticeHandler] = Inject()
    jobs: JobSettings = Inject()

    @override
    async def apps(self, req: PayAppPageReqVO) -> PayPageRespVO[PayAppRespVO]:
        name = (
            None
            if req.name is None
            else PayAppDO.name.icontains(req.name, autoescape=True, escape="\\")
        )
        page = await self.ledger.page(
            self.ledger.apps,
            req,
            (PayAppDO.status, req.status),
            where=() if name is None else (name,),
        )
        return PayPageRespVO[PayAppRespVO](items=page.items, total=page.total)

    @override
    async def app(self, identifier: int) -> PayAppRespVO:
        row = self.ledger.require(await self.ledger.apps.by_id(identifier))
        if row.app_code not in APP_CODES:
            raise ServiceException(Errors.NOT_FOUND)
        return PayAppRespVO.model_validate(row)

    @override
    async def update_app(self, req: PayAppUpdateReqVO | PayStatusReqVO) -> PayAppRespVO:
        ledger = self.ledger
        expected = None
        try:
            async with ledger.db.transaction():
                row = ledger.require(await ledger.apps.by_id(req.id, lock=True))
                if row.app_code not in APP_CODES:
                    raise ServiceException(Errors.NOT_FOUND)
                ledger.version(row.version, req.version)
                if isinstance(req, PayStatusReqVO):
                    if req.status == 1:
                        PayStartup.consumer(self.handlers, row.app_code)
                        if not self.jobs.enabled:
                            raise ServiceException(Errors.APP_DISABLED)
                    changed = await ledger.apps.update_status(row.id, req.version, req.status)
                else:
                    changed = await ledger.apps.update_version(row.id, req.version, name=req.name)
                if not changed:
                    await self.app(req.id)
                    raise ServiceException(Errors.VERSION_CONFLICT)
                expected = await self.app(req.id)
                return expected
        except DatabaseException as exc:
            if expected is None or not self._check_commit(exc):
                raise
        try:
            current = await ledger.apps.by_id(req.id)
        except DatabaseException:
            raise ServiceException(Errors.RESULT_UNKNOWN) from None
        if (
            current is None
            or current.app_code != expected.app_code
            or current.version != req.version + 1
            or current.name != expected.name
            or current.status != expected.status
        ):
            raise ServiceException(Errors.RESULT_UNKNOWN)
        return PayAppRespVO.model_validate(current)

    @staticmethod
    def _check_commit(exc: DatabaseException) -> bool:
        return database_outcome(iter_transaction_errors(exc)) in (
            TransactionOutcome.COMMITTED,
            TransactionOutcome.UNKNOWN,
        )

    @staticmethod
    def _mask(value: str) -> str:
        return value[0] + "*" * (len(value) - 2) + value[-1] if len(value) > 2 else "*" * len(value)

    def _view(self, row: PayChannelDO, app_name: str) -> PayChannelRespVO:
        if row.product == Product.MOCK and not self.ledger.mock_enabled():
            raise ServiceException(Errors.NOT_FOUND)
        return PayChannelRespVO(
            id=row.id,
            app_id=row.app_id,
            app_name=app_name,
            product=row.product,
            merchant_mask=self._mask(row.merchant_no),
            gateway_app_mask=self._mask(row.gateway_app_id),
            binding_valid=self.ledger.valid(row),
            status=row.status,
            version=row.version,
        )

    @override
    async def channels(self, req: PayChannelPageReqVO) -> PayChannelPageRespVO:
        ledger = self.ledger
        products = [
            product
            for product in Product
            if any(item.product == product for item in ledger.credentials())
            and sum(driver.product == product for driver in ledger.drivers) == 1
        ]
        page = await ledger.page(
            ledger.channels,
            req,
            (PayChannelDO.app_id, req.app_id),
            (PayChannelDO.status, req.status),
            (PayChannelDO.product, req.product),
            where=(PayChannelDO.product.in_(products),),
        )
        names = await ledger.apps.names({row.app_id for row in page.items})
        return PayChannelPageRespVO(
            items=[self._view(row, names[row.app_id]) for row in page.items],
            total=page.total,
            available_products=products,
        )

    @override
    async def channel(self, identifier: int) -> PayChannelRespVO:
        row = self.ledger.require(await self.ledger.channels.by_id(identifier))
        app = self.ledger.require(await self.ledger.apps.by_id(row.app_id))
        return self._view(row, app.name)

    @override
    async def create_channel(self, req: PayChannelCreateReqVO) -> PayChannelRespVO:
        ledger = self.ledger
        credential = ledger.credential(req.product, req.credential_ref)
        expected = None
        try:
            async with ledger.db.transaction():
                app = ledger.require(await ledger.apps.by_id(req.app_id, lock=True))
                if app.app_code not in APP_CODES:
                    raise ServiceException(Errors.NOT_FOUND)
                PayStartup.consumer(self.handlers, app.app_code)
                if await ledger.channels.by_product(app.id, req.product, lock=True) is not None:
                    raise ServiceException(Errors.PRODUCT_ALREADY_BOUND)
                row = await ledger.channels.insert(
                    PayChannelDO(
                        app_id=app.id,
                        product=req.product,
                        credential_ref=credential.credential_ref,
                        merchant_no=credential.merchant_no,
                        gateway_app_id=credential.gateway_app_id,
                        status=0,
                    )
                )
                expected = self._channel_state(row)
                return self._view(row, app.name)
        except DatabaseException as exc:
            if expected is None or not self._check_commit(exc):
                raise
        return await self._confirm_channel(expected, version=1)

    @override
    async def update_channel(self, req: PayChannelUpdateReqVO | PayStatusReqVO) -> PayChannelRespVO:
        ledger = self.ledger
        expected = None
        try:
            async with ledger.db.transaction():
                row = ledger.require(await ledger.channels.by_id(req.id, lock=True))
                ledger.version(row.version, req.version)
                app = ledger.require(await ledger.apps.by_id(row.app_id))
                if isinstance(req, PayStatusReqVO):
                    if req.status == 1:
                        PayStartup.consumer(self.handlers, app.app_code)
                        if not ledger.valid(row):
                            raise ServiceException(Errors.BINDING_INVALID)
                    changed = await ledger.channels.update_status(row.id, req.version, req.status)
                else:
                    item = ledger.credential(Product(row.product), req.credential_ref)
                    if (item.merchant_no, item.gateway_app_id) != (
                        row.merchant_no,
                        row.gateway_app_id,
                    ):
                        raise ServiceException(Errors.BINDING_INVALID)
                    changed = await ledger.channels.rotate(
                        row.id,
                        req.version,
                        merchant_no=item.merchant_no,
                        gateway_app_id=item.gateway_app_id,
                        credential_ref=item.credential_ref,
                    )
                if not changed:
                    await self.channel(req.id)
                    raise ServiceException(Errors.VERSION_CONFLICT)
                updated = ledger.require(await ledger.channels.by_id(req.id))
                expected = self._channel_state(updated)
                return self._view(updated, app.name)
        except DatabaseException as exc:
            if expected is None or not self._check_commit(exc):
                raise
        return await self._confirm_channel(expected, version=req.version + 1)

    @staticmethod
    def _channel_state(row: PayChannelDO) -> tuple[int, int, str, str, str, str, int]:
        # 掩码和绑定有效标志不能证明本次引用已生效。
        return (
            row.id,
            row.app_id,
            row.product,
            row.merchant_no,
            row.gateway_app_id,
            row.credential_ref,
            row.status,
        )

    async def _confirm_channel(
        self, expected: tuple[int, int, str, str, str, str, int], *, version: int
    ) -> PayChannelRespVO:
        try:
            current = await self.ledger.channels.by_id(expected[0])
        except DatabaseException:
            raise ServiceException(Errors.RESULT_UNKNOWN) from None
        if (
            current is None
            or current.version != version
            or self._channel_state(current) != expected
        ):
            raise ServiceException(Errors.RESULT_UNKNOWN)
        app = self.ledger.require(await self.ledger.apps.by_id(current.app_id))
        return self._view(current, app.name)
