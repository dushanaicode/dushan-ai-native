import json
from contextlib import AsyncExitStack
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import AsyncMock

import pytest
from fastapi import FastAPI
from pay_container import (
    apps,
    channel_router,
    demo_order_router,
    member_orders,
    member_refunds,
    mock_order_router,
    mock_pay_router,
    notice_router,
    order_router,
    refund_router,
    registrations,
)

from fixtures.database_fixtures import owned_table_set
from framework.common.exception import ConfigurationException, ServiceException
from framework.starter_di.decorators.di_component_metadata import DiComponentMetadata
from framework.starter_security.public import SecurityException, SecurityRealm
from framework.starter_web.public import AccessLogPolicy, RoutePolicy
from module_member.api.user.member_user_api_impl import MemberUserApiImpl
from module_member.dal.dataobject.user.member_user_do import MemberUserDO
from module_member.dal.mapper.user.member_user_mapper import MemberUserMapper
from module_member.service.user.member_user_service_impl import MemberUserServiceImpl
from module_pay.channel.contract import PaymentFact
from module_pay.channel.mock.mock_cache_key_constants import MockCacheKeyConstants
from module_pay.channel.mock.mock_channel import MockChannel
from module_pay.config.pay_settings import PaySettings
from module_pay.config.pay_startup import PayStartup
from module_pay.controller.admin.app.vo.pay_status_req_vo import PayStatusReqVO
from module_pay.controller.admin.channel.vo.pay_channel_page_req_vo import PayChannelPageReqVO
from module_pay.controller.admin.channel.vo.pay_channel_update_req_vo import PayChannelUpdateReqVO
from module_pay.controller.app.order.vo.pay_page_req_vo import PayPageReqVO
from module_pay.controller.app.order.vo.pay_version_req_vo import PayVersionReqVO
from module_pay.definitions.constants.error_code_constants import ErrorCodeConstants as Errors
from module_pay.definitions.enums.product_enum import Product
from module_pay.service.pay_config_service_impl import PayConfigServiceImpl


def routes(settings):
    server = FastAPI()
    for entry in registrations(settings):
        server.include_router(entry.router)
    return {(verb.upper(), path) for path, ops in server.openapi()["paths"].items() for verb in ops}


async def test_all_routes_are_closed_by_default_and_match_contract(trade):
    t = trade
    expected = {}
    for domain in ("admin", "member"):
        for sample in json.loads(
            (Path(__file__).parents[1] / "contracts" / f"{domain}.json").read_bytes()
        ):
            expected[sample["method"], sample["path"]] = domain, set(sample["permissions"])
    assert routes(t.ledger.settings) == set(expected)
    for router in (
        apps,
        channel_router,
        order_router,
        refund_router,
        notice_router,
        demo_order_router,
        mock_order_router,
        mock_pay_router,
        member_orders,
        member_refunds,
    ):
        prefix = "/app-api/pay" if router in (member_orders, member_refunds) else "/admin-api/pay"
        for route in router.routes:
            (verb,) = route.methods
            domain, permissions = expected[verb, prefix + route.path]
            policy = getattr(route.endpoint, RoutePolicy.ATTRIBUTE)
            assert (
                policy.requires_identity
                and policy.realm == SecurityRealm.ACCOUNT
                and policy.domain == domain
            )
            assert set(policy.permissions) == permissions and policy.permission_mode == "all"
            assert not getattr(route.endpoint, AccessLogPolicy.ATTRIBUTE).enabled
    config_snapshot = SimpleNamespace(get_config=lambda cls: t.ledger.settings)
    conditions = [
        predicate
        for cls in (MockChannel, MockCacheKeyConstants)
        for predicate in getattr(cls, DiComponentMetadata.CONDITIONS)
    ]
    assert len(conditions) == 2 and all(predicate(config_snapshot) for predicate in conditions)
    await t.second_channel(prod=True)
    assert not any(predicate(config_snapshot) for predicate in conditions)
    assert routes(t.ledger.settings) == set(expected) - {
        ("POST", "/admin-api/pay/demo-order/mock-pay"),
        ("POST", "/admin-api/pay/order/mock-pay"),
    }
    config = PayConfigServiceImpl()
    config.ledger = t.ledger
    page = await config.channels(PayChannelPageReqVO(page=1, pageSize=10))
    assert page.available_products == [Product.ALI_PC]
    assert [row.product for row in page.items] == [Product.ALI_PC]
    with pytest.raises(ServiceException) as exc:
        t.ledger.driver(Product.MOCK)
    assert exc.value.error_code == Errors.ENVIRONMENT_DENIED
    demo = await t.new()
    assert not demo.can_mock_pay
    with t.member():
        assert (await t.query.member_order(t.order)).products == [Product.ALI_PC]
        with pytest.raises(ServiceException) as exc:
            await t.orders.submit(t.submit)
        assert exc.value.error_code == Errors.CHANNEL_UNAVAILABLE
    assert await t.count("attempts") == [0]


async def test_app_binding_consumer_and_identity(trade):
    t = trade
    app = await t.ledger.apps.by_code("DEMO")
    config = PayConfigServiceImpl()
    config.ledger = t.ledger
    config.handlers = [t.handler]
    config.jobs = SimpleNamespace(enabled=True)
    off = await config.update_app(PayStatusReqVO(id=str(app.id), version=app.version, status=0))
    with pytest.raises(ServiceException) as exc:
        await t.new()
    assert exc.value.error_code == Errors.APP_DISABLED
    enable = PayStatusReqVO(id=off.id, version=off.version, status=1)
    config.handlers = [t.handler, t.handler]
    with pytest.raises(ConfigurationException):
        await config.update_app(enable)
    config.handlers = [t.handler]
    assert (await config.update_app(enable)).status == 1
    with pytest.raises(ServiceException) as exc:
        await config.update_app(enable)
    assert exc.value.error_code == Errors.VERSION_CONFLICT
    startup = PayStartup()
    startup.settings = t.ledger.settings
    channel = await t.ledger.channels.by_product(app.id, Product.MOCK)
    channel.merchant_no = "WRONG"
    with pytest.raises(ConfigurationException):
        startup.validate_bindings([app], [channel])
    channel.merchant_no = "MOCK"
    channel.credential_ref = "EXPIRED"
    with pytest.raises(ConfigurationException):
        startup.validate_bindings([app], [channel])
    t.orders.members.lock_enabled_user.return_value = False
    with pytest.raises(ServiceException) as exc:
        await t.new()
    assert exc.value.error_code == Errors.MEMBER_UNAVAILABLE
    assert await t.count("orders", "demos") == [0, 0]


async def test_member_disabled_before_first_order_write(trade, monkeypatch):
    t = trade
    member_id = t.create.member_id
    mapper = MemberUserMapper()
    mapper.session_provider = t.db
    api = MemberUserApiImpl()
    api.members = mapper
    api.member_user_service = MemberUserServiceImpl()
    api.member_user_service.member_user_mapper = mapper
    t.orders.members = api
    async with AsyncExitStack() as stack:
        entry = t.db._transactions.registry.acquire(readonly=False)
        stack.callback(entry.release)
        await stack.enter_async_context(owned_table_set(entry.engine, [MemberUserDO.__table__]))
        await mapper.insert(MemberUserDO(id=member_id, status=1))
        snapshot = await api.get_user(member_id)
        assert snapshot.status == 1
        lock_user = AsyncMock(wraps=mapper.select_by_id_for_update)
        monkeypatch.setattr(mapper, "select_by_id_for_update", lock_user)
        create_order = t.demo.orders.create_order

        async def disable_then_create(*args):
            # 旧快照已读，独立提交停用后才允许支付服务处理首次写入。
            async with t.db.transaction(propagation="requires_new"):
                await mapper.update_by_id(MemberUserDO(id=member_id, status=0))
            return await create_order(*args)

        monkeypatch.setattr(t.demo.orders, "create_order", disable_then_create)
        with pytest.raises(ServiceException) as exc:
            await t.new()
        assert exc.value.error_code == Errors.MEMBER_UNAVAILABLE
        lock_user.assert_awaited_once_with(member_id)
        assert (await api.get_user(member_id)).status == 0
        assert await t.count("orders", "demos") == [0, 0]


async def test_owner_sql_predicates_cross_sessions_and_revocation(trade):
    t = trade
    await t.waiting()
    version = PayVersionReqVO(id=str(t.order), version=2)
    with pytest.raises(SecurityException):
        await t.query.member_order(t.order)
    with t.member("202"):
        assert (await t.query.member_page(PayPageReqVO(page=1, pageSize=5))).total == 0
        with pytest.raises(SecurityException):
            await t.demo.mock_pay(t.mark)
        for operation in (
            t.query.member_order(t.order),
            t.orders.submit(t.submit),
            t.orders.sync(version, member=True, close=False),
            t.orders.sync(version, member=True, close=True),
        ):
            with pytest.raises(ServiceException) as exc:
                await operation
            assert exc.value.error_code == Errors.NOT_FOUND
    t.ledger.auth.has_permissions.return_value = False
    assert not (await t.demo.get(t.id)).can_mock_pay
    with pytest.raises(SecurityException):
        await t.demo.mock_pay(t.mark)
    assert (await t.channel.query(t.channel.submits[0])).result == "PROCESSING"
    t.ledger.auth.has_permissions.return_value = True
    await t.demo.mock_pay(t.mark)
    await t.dispatch()
    refund = await t.demo.refund(await t.refund_body())
    with t.member("202"):
        with pytest.raises(ServiceException) as exc:
            await t.query.member_refund(int(refund.id))
        assert exc.value.error_code == Errors.NOT_FOUND


async def test_callback_scope_and_fact_kind_cannot_be_interchanged(trade):
    t = trade
    await t.waiting()
    fact = await t.channel.mark(t.channel.submits[0])
    t.job.capabilities = {"pay.notify.lookup"}
    with pytest.raises(SecurityException):
        await t.receiver.accept_payment(fact)
    t.job.capabilities = {"pay.notify.accept"}
    assert await t.receiver.accept_refund(fact) == "REJECTED"
    assert await t.count("receipts", "notices") == [0, 0]
    assert await t.receiver.accept_payment(fact) == "COMMITTED"
    assert await t.receiver.accept_payment(fact) == "DUPLICATE"
    assert await t.count("receipts", "notices") == [1, 1]


@pytest.mark.parametrize("stage", ["query", "refund", "query_refund"])
async def test_qb13_mock_rotation_preserves_historical_facts(trade, monkeypatch, stage):
    t = trade
    cfg = json.loads((Path(__file__).parents[1] / "contracts/local-config.json").read_bytes())
    cfg["credentials"].append(dict(cfg["credentials"][0], credential_ref="NEW_MOCK"))
    t.channel.settings = t.ledger.settings = PaySettings.model_validate(cfg)
    config = PayConfigServiceImpl()
    config.ledger = t.ledger
    if stage == "query":
        waiting = await t.waiting()
        await t.channel.mark(t.channel.submits[0])
    else:
        body = await t.paid()
        if stage == "query_refund":
            with monkeypatch.context() as m:
                m.setattr(t.channel, "parse_notify", AsyncMock(side_effect=TimeoutError))
                refund = await t.demo.refund(body)
            assert refund.state == "UNKNOWN"
    before = t.channel.results.copy()
    binding = t.channel.submits[0].binding
    row = await t.ledger.channels.by_id(binding.channel_id)
    await config.update_channel(
        PayChannelUpdateReqVO(id=str(row.id), version=row.version, credentialRef="NEW_MOCK")
    )
    if stage == "query":
        await t.orders.sync(
            PayVersionReqVO(id=str(t.order), version=waiting.version), member=False, close=False
        )
        assert (await t.ledger.order(t.order)).state == "PAID"
    else:
        if stage == "refund":
            await t.demo.refund(body)
        else:
            await t.refunds.sync(int(refund.id), refund.version)
        assert (await t.ledger.order(t.order)).state == "REFUNDED"
        assert len(t.channel.refunds) == 1
    assert before.items() <= t.channel.results.items()
    assert await t.dispatch() == 1
    demo = await t.demo.get(t.id)
    assert demo.paid and demo.refunded == (stage != "query")


async def test_qb13_mock_wrong_collection_identity_is_a_conflict(trade):
    t = trade
    body = await t.paid()
    key = next(iter(t.channel.results))
    fact = PaymentFact.model_validate_json(t.channel.results[key])
    other = fact.binding.model_copy(update={"channel_id": fact.binding.channel_id + 1})
    t.channel.results[key] = fact.model_copy(update={"binding": other}).model_dump_json()
    refund = await t.demo.refund(body)
    row = await t.ledger.refunds.by_id(int(refund.id))
    assert (row.state, row.last_code) == ("UNKNOWN", "FACT_MISMATCH")
    assert (await t.ledger.order(t.order)).review_code == "FACT_MISMATCH"
    assert len(t.channel.results) == 1
