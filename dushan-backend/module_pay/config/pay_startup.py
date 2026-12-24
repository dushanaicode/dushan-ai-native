from collections.abc import Sequence
from typing import NoReturn

from framework.common.enums import ApplicationEnvironmentEnum
from framework.common.exception import ConfigurationException
from framework.starter_database.public import DatabaseSettings, SessionProvider
from framework.starter_di.public import Inject, post_construct_hook, service
from framework.starter_job.public import JobSettings
from framework.starter_security.public import SecuritySettings, WorkloadProvider
from module_member.api.user.member_user_api import MemberUserApi
from module_pay.config.alipay_settings import AlipaySettings
from module_pay.config.credential_validator import CredentialValidator
from module_pay.config.mock_settings import MockSettings
from module_pay.config.pay_settings import PaySettings
from module_pay.dal.dataobject.pay_app_do import PayAppDO
from module_pay.dal.dataobject.pay_channel_do import PayChannelDO
from module_pay.dal.mapper.pay_app_mapper import PayAppMapper
from module_pay.dal.mapper.pay_channel_mapper import PayChannelMapper
from module_pay.definitions.constants.pay_types import APP_CODES, AppCode
from module_pay.spi.notice.pay_notice_handler import PayNoticeHandler
from module_pay.spi.workload.pay_workload_capabilities import PayWorkloadCapabilities


@service
class PayStartup:
    settings: PaySettings = Inject()
    environment: ApplicationEnvironmentEnum = Inject()
    database: DatabaseSettings = Inject()
    security: SecuritySettings = Inject()
    jobs: JobSettings = Inject()
    workloads: WorkloadProvider = Inject()
    members: MemberUserApi = Inject()
    validators: list[CredentialValidator] = Inject()
    handlers: list[PayNoticeHandler] = Inject()
    policy: PayWorkloadCapabilities = Inject()

    @staticmethod
    def invalid(field: str) -> NoReturn:
        raise ConfigurationException(
            msg="支付配置无效，请检查 {}", message_key="pay.config.invalid", format_args=(field,)
        )

    @staticmethod
    def validate_consumer(handlers: Sequence[PayNoticeHandler]) -> dict[AppCode, PayNoticeHandler]:
        by_code = {handler.app_code: handler for handler in handlers}
        if (
            len(by_code) != len(handlers)
            or "DEMO" not in by_code
            or not by_code.keys() <= APP_CODES
        ):
            PayStartup.invalid("pay.notice.app_code")
        return by_code

    @staticmethod
    def consumer(handlers: Sequence[PayNoticeHandler], app_code: AppCode) -> PayNoticeHandler:
        by_code = PayStartup.validate_consumer(handlers)
        if app_code not in by_code:
            PayStartup.invalid("pay.notice.app_code")
        return by_code[app_code]

    def validate_bindings(self, apps: Sequence[PayAppDO], channels: Sequence[PayChannelDO]) -> None:
        ids = {app.id for app in apps}
        codes = {app.app_code for app in apps}
        if (
            len(ids) != len(apps)
            or len(codes) != len(apps)
            or "DEMO" not in codes
            or not codes.issubset(APP_CODES)
            or any(app.status not in (0, 1) for app in apps)
        ):
            self.invalid("pay_app.app_code")
        credentials = {item.credential_ref: item for item in self.settings.credentials}
        products = set()
        for channel in channels:
            key = (channel.app_id, channel.product)
            if channel.app_id not in ids or key in products or channel.status not in (0, 1):
                self.invalid("pay_channel.product")
            products.add(key)
            # 停用不撤销历史查单、退款和验签责任，仍须解析到相同的收款主体。
            if channel.credential_ref not in credentials:
                self.invalid("pay_channel.credential_ref")
            item = credentials[channel.credential_ref]
            if (channel.product, channel.merchant_no, channel.gateway_app_id) != (
                item.product,
                item.merchant_no,
                item.gateway_app_id,
            ):
                self.invalid("pay_channel.identity")
            if isinstance(item, AlipaySettings) and item.sandbox:
                self.invalid("pay_channel.sandbox")

    async def validate_material(self, validators: Sequence[CredentialValidator]) -> None:
        for item in self.settings.credentials:
            if isinstance(item, MockSettings):
                continue
            matches = [v for v in validators if v.product == item.product]
            if len(matches) != 1:
                self.invalid("config.models.pay.credentials")
            await matches[0].validate_credentials(item)

    @post_construct_hook
    async def validate(self) -> None:
        if self.environment.value != self.settings.mode:
            self.invalid("config.models.pay.mode")
        if not self.database.enabled or self.database.id_strategy != "snowflake":
            self.invalid("config.models.database")
        if not self.security.enabled or not {"admin", "member"}.issubset(self.security.domains):
            self.invalid("config.models.security.domains")
        identity = await self.workloads.authenticate(
            "module_pay",
            application_id=self.security.application_id,
            domain="admin",
            capability="pay.notify.lookup",
        )
        if not self.policy.capabilities().keys() <= identity.capabilities:
            self.invalid("pay.workload")
        # 数据库启动步骤在依赖注入之后，校验用独立受管主库会话。
        async with SessionProvider(self.database).lifespan() as db:
            apps = PayAppMapper()
            channels = PayChannelMapper()
            apps.session_provider = db
            channels.session_provider = db
            rows = await apps.registered()
            self.validate_bindings(rows, await channels.registered())
        consumers = self.validate_consumer(self.handlers)
        if (
            consumers.keys() != {row.app_code for row in rows}
            or ("TRADE" in consumers) != self.policy.trade_enabled
        ):
            self.invalid("pay.notice.app_code")
        await self.validate_material(self.validators)
        # 启收要求有调度能力，普通 Web 进程不争抢 owner。
        if any(row.status == 1 for row in rows) and not self.jobs.enabled:
            self.invalid("config.models.job.enabled")
