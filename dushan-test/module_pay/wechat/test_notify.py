import asyncio
import base64
import json
import secrets
import time
from datetime import datetime
from urllib.parse import urlencode

import httpx
import pytest
from cryptography.hazmat.primitives import hashes
from cryptography.hazmat.primitives.asymmetric import padding
from sqlalchemy import select
from sqlalchemy.ext.asyncio import create_async_engine
from test_wechat import notification, payment, signed_headers

from fixtures.config_factory import ConfigFactory
from fixtures.database_fixtures import owned_tables
from framework.starter_database.public import DatabaseException
from framework.starter_di.public import Inject, service
from framework.starter_di.starter.di_starter import DiStarter
from framework.starter_protection.ratelimiter.rate_limit_result import RateLimitResult
from framework.starter_security.public import SecurityContext
from framework.starter_web.public import AccessLogPolicy, RoutePolicy
from framework.starter_web.routing.router_registration import RouterRegistration
from module_pay.channel.alipay.alipay_channel import AlipayChannel
from module_pay.channel.contract import PayChannel, PayFactReceiver, PaymentRequest
from module_pay.channel.transport import PayTransport
from module_pay.channel.wechat.wechat_channel import WechatChannel
from module_pay.controller.admin.notify.notify_controller import notify_router
from module_pay.controller.admin.notify.notify_handler import NotifyHandler
from module_pay.dal.dataobject.pay_app_do import PayAppDO
from module_pay.dal.dataobject.pay_channel_do import PayChannelDO
from server.bootstrap.bootstrap_step_spec import APP_BOOTSTRAP_STEPS
from server.starter_server import StarterServer

pytestmark = pytest.mark.unit


@service(interface=PayFactReceiver)
class Receiver(PayFactReceiver):
    security: SecurityContext = Inject()

    def __init__(self):
        self.accepted = []
        self.result = "COMMITTED"

    async def accept_payment(self, fact):
        return await self._record("payment", fact)

    async def accept_refund(self, fact):
        return await self._record("refund", fact)

    async def _record(self, kind, fact):
        assert self.security.current() is None
        assert self.security.current_workload().capabilities == {"pay.notify.accept"}
        self.accepted.append((kind, fact))
        if self.result == "DB_ERROR":
            raise DatabaseException()
        if self.result == "SLOW":
            await asyncio.sleep(10)
        if fact.amount_fen != 12345:
            return "REJECTED"
        return self.result


def alipay_body(keys):
    fields = dict(
        app_id="2026122000000000",
        seller_id="2088000000000000",
        out_trade_no="ALI123456",
        trade_no="202612200001",
        total_amount="123.45",
        trade_status="TRADE_SUCCESS",
        gmt_payment="2026-12-20 18:00:00",
        charset="utf-8",
        notify_id="N01",
        notify_type="trade_status_sync",
        subject="SECRET_MARKER + 100%",
    )
    signed = "&".join(f"{key}={fields[key]}" for key in sorted(fields)).encode()
    raw = keys.platform.sign(signed, padding.PKCS1v15(), hashes.SHA256())
    return urlencode(dict(fields, sign_type="RSA2", sign=base64.b64encode(raw))).encode()


async def test_three_public_routes_with_real_workloads(
    settings, keys, config_dir, tmp_path, monkeypatch, caplog
):
    assert len(notify_router.routes) == 3
    for route in notify_router.routes:
        assert route.methods == {"POST"}
        assert route.endpoint.__web_access_policy__ == RoutePolicy.public()
        assert route.endpoint.__web_access_log__ == AccessLogPolicy(enabled=False)

    # 仅向本测试容器提供 C 的独占组件和 B 的替身，不修改公共装配。
    original_open = DiStarter.open

    async def open_for_test(self, components, **kwargs):
        selected = [c for c in components if PayFactReceiver not in c.__mro__]
        selected.extend([PayTransport, WechatChannel, AlipayChannel, NotifyHandler, Receiver])
        return await original_open(self, tuple(dict.fromkeys(selected)), **kwargs)

    monkeypatch.setattr(DiStarter, "open", open_for_test)
    settings["credentials"].append(
        dict(
            mode="dev",
            product="ALI_PC",
            credential_ref="ali-test",
            merchant_no="2088000000000000",
            gateway_app_id="2026122000000000",
            sandbox=False,
            private_key=keys.cfg["private_key"],
            platform_public_key=keys.cfg["platform_public_key"],
        )
    )
    env = {
        "NATIVE_PAY_" + key.upper(): value if isinstance(value, str) else json.dumps(value)
        for key, value in settings.items()
    }
    values = ConfigFactory.values()
    values["modules"]["enabled"] = ["framework", "system", "infra", "member", "pay"]
    models = values["config"]["models"]
    url = f"sqlite+aiosqlite:///{(tmp_path / 'notify.db').as_posix()}"
    models["database"].update(
        enabled=True,
        health_check_enabled=False,
        id_strategy="snowflake",
        snowflake_machine_id=673,
        sources=[dict(name="primary", role="primary", weight=100, pool=None, tls=None, url=url)],
    )
    models["security"].update(enabled=True)
    models["data_permission"].update(enabled=True, cache_enabled=False)
    models["ip"].update(enabled=True, local_enabled=False, online_enabled=False)
    models["system"].update(
        workload_credential=secrets.token_hex(32),
        message_signing_key=secrets.token_hex(32),
        sms_callback_token=secrets.token_hex(32),
        allowed_origins=["http://testserver"],
    )
    values["log"].update(enable_file_overall=False, console_level="WARNING")
    steps = tuple(
        step
        for step in APP_BOOTSTRAP_STEPS
        if step.name
        in {
            "配置绑定",
            "Loguru 日志",
            "模块定义与国际化",
            "地区与 IP 资源",
            "保护资源",
            "数据库资源",
            "数据权限",
            "本站安全资源",
        }
    )
    app = StarterServer.create_app(
        base_dir=config_dir(values),
        app_env="dev",
        environ=env,
        steps=steps,
        routers=[RouterRegistration(notify_router)],
    )
    engine = create_async_engine(url)
    tables = [PayAppDO.__table__, PayChannelDO.__table__]
    async with owned_tables(engine, tables=tables):
        async with engine.begin() as conn:
            audit = dict(
                status=0, create_time=datetime(2026, 12, 20), update_time=datetime(2026, 12, 20)
            )
            await conn.execute(
                tables[0].insert().values(id=1, app_code="DEMO", name="Demo", **audit)
            )
            for identifier, cfg in enumerate(settings["credentials"], 12):
                await conn.execute(
                    tables[1]
                    .insert()
                    .values(
                        id=identifier,
                        app_id=1,
                        product=cfg["product"],
                        merchant_no=cfg["merchant_no"],
                        gateway_app_id=cfg["gateway_app_id"],
                        credential_ref=cfg["credential_ref"],
                        **audit,
                    )
                )
        async with app.router.lifespan_context(app):
            container = app.state.application_context.container
            with app.state.application_context.execution():
                receiver = container.get(PayFactReceiver)
                transport = container.get(PayTransport)
                handler = container.get(NotifyHandler)
                limiter = handler.protection.rate_limiter
            root = "/admin-api/pay/notify"
            async with httpx.AsyncClient(
                transport=httpx.ASGITransport(app=app), base_url="http://testserver"
            ) as client:
                for kind in ("PAYMENT", "REFUND"):
                    path = f"{root}/wechat/12/{kind.lower()}"
                    body, headers = notification(keys, kind, int(time.time()))
                    for result, expected in (
                        ("COMMITTED", 204),
                        ("DUPLICATE", 204),
                        ("UNKNOWN", 503),
                        ("REJECTED", 400),
                        ("DB_ERROR", 503),
                    ):
                        receiver.result = result
                        response = await client.post(path, content=body, headers=headers)
                        assert response.status_code == expected
                        assert response.headers["cache-control"] == "no-store"
                        assert response.content == (b"" if expected == 204 else b'{"code":"FAIL"}')
                        assert receiver.accepted[-1][0] == kind.lower()
                        print("POST", path, expected, result)
                    count = len(receiver.accepted)
                    assert (
                        await client.post(path, content=body + b" ", headers=headers)
                    ).status_code == 400
                    assert (
                        await client.post(
                            path.replace("/12/", "/13/"), content=body, headers=headers
                        )
                    ).status_code == 400
                    assert len(receiver.accepted) == count
                path = f"{root}/wechat/12/payment"
                receiver.result = "COMMITTED"
                body, headers = notification(
                    keys, "PAYMENT", int(time.time()), amount={"total": 1, "currency": "CNY"}
                )
                assert (await client.post(path, content=body, headers=headers)).status_code == 400
                assert receiver.accepted[-1][1].amount_fen == 1
                with app.state.application_context.execution():
                    adapters = container.get(list[PayChannel])
                    assert all(
                        api.transport is transport
                        for api in adapters
                        if api.product in ("WX_NATIVE", "ALI_PC")
                    )
                    wechat = next(api for api in adapters if api.product == "WX_NATIVE")
                    order = PaymentRequest(
                        binding=receiver.accepted[0][1].binding,
                        attempt_id=21,
                        subject="订单",
                        amount_fen=12345,
                        currency="CNY",
                        out_trade_no="PAY123456",
                        expires_at=datetime(2026, 12, 20, 10, 15),
                    )

                    def gateway(request):
                        raw = json.dumps(payment()).encode()
                        return httpx.Response(
                            200, content=raw, headers=signed_headers(keys, raw, int(time.time()))
                        )

                    monkeypatch.setattr(
                        transport.client, "_transport", httpx.MockTransport(gateway)
                    )
                    observed = await wechat.query(order)
                    assert observed.result == "SUCCESS"
                    assert observed.model_dump(exclude={"verified"}) == receiver.accepted[0][
                        1
                    ].model_dump(exclude={"verified"})
                assert (await client.post(path, content=body)).status_code == 415
                assert (
                    await client.post(path, content=b"x" * 65537, headers=headers)
                ).status_code == 413

                async def chunks():
                    yield b"x" * 65535
                    yield b"xx"

                assert (
                    await client.post(path, content=chunks(), headers=headers)
                ).status_code == 413
                path = f"{root}/alipay/13"
                ali = alipay_body(keys)
                headers = {"Content-Type": "application/x-www-form-urlencoded; charset=UTF-8"}
                for result in ("COMMITTED", "DUPLICATE", "UNKNOWN", "REJECTED", "DB_ERROR"):
                    receiver.result = result
                    response = await client.post(path, content=ali, headers=headers)
                    assert response.status_code == 200 and response.headers[
                        "content-type"
                    ].startswith("text/plain")
                    assert response.content == (
                        b"success" if result in ("COMMITTED", "DUPLICATE") else b"failure"
                    )
                    assert receiver.accepted[-1][0] == "payment"
                    print("POST", path, response.status_code, response.text, result)
                count = len(receiver.accepted)
                redirect = await client.get(path)
                assert redirect.json()["code"] == 405
                for bad in (
                    ali + b"&sign=extra",
                    ali + b"&seller_id=2",
                    ali.replace(b"123.45", b"123.44"),
                ):
                    assert (
                        await client.post(path, content=bad, headers=headers)
                    ).content == b"failure"
                assert (
                    await client.post(root + "/alipay/013", content=ali, headers=headers)
                ).content == b"failure"
                assert len(receiver.accepted) == count
                assert "SECRET_MARKER" not in caplog.text
                path = f"{root}/wechat/12/payment"
                body, headers = notification(keys, "PAYMENT", int(time.time()))
                receiver.result = "SLOW"
                started = time.monotonic()
                assert (await client.post(path, content=body, headers=headers)).status_code == 503
                assert time.monotonic() - started < 5
                assert not handler._slots.locked()
                receiver.result = "COMMITTED"
                assert (await client.post(path, content=body, headers=headers)).status_code == 204

                async def rejected(operation, subject):
                    assert operation == "pay.notify" and subject.identifier == "WX_NATIVE"
                    return RateLimitResult("rejected")

                monkeypatch.setattr(limiter, "acquire", rejected)
                assert (await client.post(path, content=b"")).status_code == 429
        assert transport.client.is_closed
        async with engine.connect() as conn:
            for table in tables:
                rows = (await conn.execute(select(table))).all()
                assert all(row.status == 0 and "SECRET_MARKER" not in str(row) for row in rows)
