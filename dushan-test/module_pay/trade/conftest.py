"""交易边界使用真实 Mapper 和事务。替身只提供账户、会员查询和隔离渠道的存储。"""

import json
import os
import secrets
from contextlib import AsyncExitStack, contextmanager
from pathlib import Path
from types import SimpleNamespace
from typing import get_type_hints
from unittest.mock import AsyncMock

import pytest
import pytest_asyncio
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import create_async_engine
from sqlalchemy.schema import sort_tables

from fixtures.config_factory import ConfigFactory
from fixtures.database_fixtures import owned_mysql_checkout, owned_tables, verified_lifespan
from fixtures.resource_ownership import owned_mysql_database
from framework.common.page import PageSettings
from framework.starter_database.pagination.sql_paginator import SqlPaginator
from framework.starter_database.public import BaseDO, DatabaseSettings, SessionProvider
from framework.starter_security.public import SecurityRealm
from module_pay.api.order.pay_order_api_impl import PayOrderApiImpl
from module_pay.api.refund.pay_refund_api_impl import PayRefundApiImpl
from module_pay.channel.contract import PaymentAction, PaymentFact, SubmitResult
from module_pay.channel.mock.mock_channel import MockChannel
from module_pay.config.pay_settings import PaySettings
from module_pay.controller.admin.demo_order.vo.pay_demo_order_create_req_vo import (
    PayDemoOrderCreateReqVO,
)
from module_pay.controller.admin.demo_order.vo.pay_demo_order_mock_pay_req_vo import (
    PayDemoOrderMockPayReqVO,
)
from module_pay.controller.admin.demo_order.vo.pay_demo_order_refund_req_vo import (
    PayDemoOrderRefundReqVO,
)
from module_pay.controller.app.order.vo.pay_submit_req_vo import PaySubmitReqVO
from module_pay.dal.dataobject.pay_app_do import PayAppDO
from module_pay.dal.dataobject.pay_channel_do import PayChannelDO
from module_pay.definitions.enums.channel_result_enum import ChannelResult
from module_pay.definitions.enums.product_enum import Product
from module_pay.service.pay_demo_order_service_impl import PayDemoOrderServiceImpl
from module_pay.service.pay_fact_receiver import PayFactReceiverImpl
from module_pay.service.pay_ledger_service_impl import PayLedgerServiceImpl
from module_pay.service.pay_notice_service_impl import PayNoticeServiceImpl
from module_pay.service.pay_order_service_impl import PayOrderServiceImpl
from module_pay.service.pay_query_service_impl import PayQueryServiceImpl
from module_pay.service.pay_refund_service_impl import PayRefundServiceImpl
from module_pay.spi.demo.demo_notice_handler import DemoNoticeHandler

ROOT = Path(__file__).resolve().parents[3]


class TestChannel(MockChannel):
    __test__ = False

    def __init__(self, db):
        super().__init__()
        self.db = db
        self.results = {}
        self.submits = []
        self.refunds = []

    async def _exchange(self, key, result, *, expected=None):
        assert not self.db.in_transaction()
        if result is not None and self.results.get(key) == expected:
            self.results[key] = result.model_dump_json()
        return self.results.get(key)

    async def submit(self, request):
        assert not self.db.in_transaction()
        self.submits.append(request)
        return await super().submit(request)

    async def refund(self, request):
        self.refunds.append(request)
        return await super().refund(request)


class Trade:
    def __init__(self, db):
        self.db = db
        self.ledger = ledger = PayLedgerServiceImpl()
        ledger.db = db
        ledger.settings = PaySettings.model_validate_json(
            (Path(__file__).parents[1] / "contracts/local-config.json").read_bytes()
        )
        self.user = SimpleNamespace(realm=SecurityRealm.ACCOUNT, domain="admin", account_id="101")
        self.job = SimpleNamespace(audience="module_pay", capabilities=set())
        ledger.security = SimpleNamespace(
            require=lambda: self.user,
            current_workload=lambda: self.job if self.job.capabilities else None,
        )
        ledger.auth = SimpleNamespace(has_permissions=AsyncMock(return_value=True))
        self.channel = TestChannel(db)
        self.channel.settings = ledger.settings
        ledger.drivers = [self.channel]
        types = get_type_hints(PayLedgerServiceImpl)
        for name in (
            "apps",
            "channels",
            "orders",
            "attempts",
            "receipts",
            "refunds",
            "notices",
            "logs",
            "demos",
        ):
            mapper = types[name]()
            mapper.session_provider = db
            mapper.paginator = SqlPaginator(ConfigFactory.build(PageSettings, "page"))
            setattr(ledger, name, mapper)

        self.receiver = PayFactReceiverImpl()
        self.orders = PayOrderServiceImpl()
        self.refunds = PayRefundServiceImpl()
        self.query = PayQueryServiceImpl()
        self.demo = PayDemoOrderServiceImpl()
        self.handler = DemoNoticeHandler()
        self.notices = PayNoticeServiceImpl()
        for service in (
            self.receiver,
            self.orders,
            self.refunds,
            self.query,
            self.demo,
            self.handler,
            self.notices,
        ):
            service.ledger = ledger
        self.refunds.handlers = self.notices.handlers = [self.handler]
        self.query.orders = self.orders
        self.orders.receiver = self.refunds.receiver = self.receiver
        self.demo.pay_orders = self.orders
        self.order_api = self.demo.orders = PayOrderApiImpl()
        self.demo.orders.orders = self.orders
        self.refund_api = self.demo.refunds = PayRefundApiImpl()
        self.demo.refunds.refunds = self.refunds
        self.orders.members = self.query.members = self.demo.members = SimpleNamespace(
            lock_enabled_user=AsyncMock(return_value=True),
            get_user_map=AsyncMock(return_value={201: SimpleNamespace(nickname="渡山")}),
        )
        self.create = PayDemoOrderCreateReqVO(
            requestKey="A" * 32, memberId="201", title="测试订单", amountFen=12345
        )

    @contextmanager
    def member(self, account="201"):
        user = self.user
        self.user = SimpleNamespace(
            realm=SecurityRealm.ACCOUNT, domain="member", account_id=account
        )
        try:
            yield
        finally:
            self.user = user

    async def second_channel(self, *, prod=False, bind=True):
        cfg = json.loads((Path(__file__).parents[1] / "contracts/local-config.json").read_bytes())
        if prod:
            cfg.update(mode="prod", mock_enabled=False, credentials=[])
        cfg["callback_origin"] = "https://pay.example"
        cfg["credentials"].append(
            dict(
                mode=cfg["mode"],
                product="ALI_PC",
                merchant_no="123",
                gateway_app_id="456",
                credential_ref="PRIMARY",
                sandbox=False,
                private_key=secrets.token_hex(32),
                platform_public_key=secrets.token_hex(32),
            )
        )
        self.ledger.settings = PaySettings.model_validate(cfg)
        if bind:
            app = await self.ledger.apps.by_code("DEMO")
            async with self.db.transaction():
                await self.ledger.channels.insert(
                    PayChannelDO(
                        app_id=app.id,
                        product="ALI_PC",
                        merchant_no="123",
                        gateway_app_id="456",
                        credential_ref="PRIMARY",
                        status=1,
                    )
                )

        async def submit(request):
            assert not self.db.in_transaction()
            fact = PaymentFact(
                binding=request.binding,
                out_trade_no=request.out_trade_no,
                trade_no=None,
                amount_fen=None,
                currency=None,
                occurred_at=None,
                result=ChannelResult.PROCESSING,
                verified={"SIGNATURE"},
                failure=None,
            )
            return SubmitResult(
                fact=fact,
                payment_action=PaymentAction(
                    product=Product.ALI_PC,
                    attempt_id=request.attempt_id,
                    action="NONE",
                    payload=None,
                ),
            )

        other = SimpleNamespace(product=Product.ALI_PC, submit=AsyncMock(side_effect=submit))
        self.ledger.drivers = [other] if prod else [other, self.channel]
        return other

    async def dispatch(self):
        previous = self.job.capabilities
        self.job.capabilities = {"pay.notice.dispatch"}
        try:
            return await self.notices.sweep()
        finally:
            self.job.capabilities = previous

    async def new(self):
        demo = await self.demo.create(self.create)
        self.id = int(demo.id)
        self.order = int(demo.pay_order_id)
        self.submit = PaySubmitReqVO(
            orderId=str(self.order), version=demo.order_version, product="MOCK", requestKey="B" * 32
        )
        return demo

    async def waiting(self):
        await self.new()
        with self.member():
            result = await self.orders.submit(self.submit)
        self.mark = PayDemoOrderMockPayReqVO(
            id=str(self.id),
            attemptId=str(result.attempt_id),
            version=1,
            orderVersion=result.version,
        )
        return result

    async def paid(self):
        await self.waiting()
        await self.demo.mock_pay(self.mark)
        await self.dispatch()
        return await self.refund_body()

    async def refund_body(self):
        demo = await self.demo.get(self.id)
        return PayDemoOrderRefundReqVO(
            id=str(self.id),
            orderVersion=demo.order_version,
            version=demo.version,
            bizRefundNo="C" * 32,
            reasonCode="CUSTOMER_REQUEST",
        )

    async def count(self, *names):
        async with self.db.read_session(force_primary=True) as session:
            return [
                await session.scalar(
                    select(func.count()).select_from(getattr(self.ledger, name).model)
                )
                for name in names
            ]

    async def update(self, mapper, identifier, **values):
        async with self.db.transaction():
            assert await mapper.update_by_condition(values, mapper.model.id == identifier) == 1


@pytest_asyncio.fixture(params=[pytest.param("sqlite", marks=pytest.mark.unit), "mysql"])
async def trade(request, tmp_path):
    if request.param == "mysql" and "DUSHAN_SYSTEM_RESOURCES" not in os.environ:
        pytest.skip("需要私有 MySQL 资源清单")
    async with AsyncExitStack() as stack:
        checkout = None
        if request.param == "mysql":
            resources, name, _ = stack.enter_context(
                owned_mysql_database(
                    resource_value=os.environ["DUSHAN_SYSTEM_RESOURCES"],
                    default_prefix="pay_trade_",
                    purpose="pay_trade",
                    repo_root=ROOT,
                    sql_files=(ROOT / "dushan-backend/sql/mysql/pay/00_module_pay.sql",),
                )
            )
            url = (
                f"mysql+aiomysql://root@127.0.0.1:{resources['mysql_port']}/{name}?charset=utf8mb4"
            )
            checkout = owned_mysql_checkout(resources, name)
        else:
            url = f"sqlite+aiosqlite:///{(tmp_path / 'pay.db').as_posix()}"
            tables = sort_tables(
                [t for t in BaseDO.metadata.tables.values() if t.name.startswith("pay_")]
            )
            await stack.enter_async_context(owned_tables(create_async_engine(url), tables=tables))
        cfg = ConfigFactory.values()["config"]["models"]["database"]
        cfg.update(
            enabled=True,
            health_check_enabled=False,
            id_strategy="snowflake",
            snowflake_machine_id=673,
            sources=[
                dict(name="primary", role="primary", weight=100, pool=None, tls=None, url=url)
            ],
        )
        db = await stack.enter_async_context(
            verified_lifespan(
                SessionProvider(DatabaseSettings.model_validate(cfg)).lifespan(), checkout
            )
        )
        container = Trade(db)
        with db.scope(account_id="101"):
            ledger = container.ledger
            credential = ledger.settings.credentials[0]
            async with db.transaction():
                app = await ledger.apps.insert(PayAppDO(app_code="DEMO", name="示例", status=1))
                await ledger.channels.insert(
                    PayChannelDO(
                        app_id=app.id,
                        status=1,
                        product=credential.product,
                        merchant_no=credential.merchant_no,
                        gateway_app_id=credential.gateway_app_id,
                        credential_ref=credential.credential_ref,
                    )
                )
            yield container
