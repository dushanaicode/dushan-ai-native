import asyncio
from contextlib import asynccontextmanager
from datetime import datetime
from types import SimpleNamespace
from unittest.mock import AsyncMock
from uuid import uuid4

import pymysql
import pytest
import pytest_asyncio
from fastapi import Request
from httpx import URL, ASGITransport, AsyncClient
from pydantic import SecretStr

from framework.common.exception import GlobalErrorCodeConstants
from framework.starter_cache.public import CacheHandler
from framework.starter_mq.public import MessageResultUnknown
from framework.starter_security.public import (
    SecurityErrorCodes,
    SecurityException,
    SecurityRealm,
    SecurityService,
)
from framework.starter_web.public import RoutePolicy
from module_system.dal.cache.system_cache_key_constants import SystemCacheKeyConstants
from module_system.dal.mapper.sms.sms_log_mapper import SmsLogMapper
from module_system.definitions.constants.error_code_constants import ErrorCodeConstants
from module_system.definitions.constants.public_context_constants import PublicContextConstants
from module_system.definitions.enums.sms.sms_receive_status_enum import SmsReceiveStatusEnum
from module_system.definitions.enums.sms.sms_send_status_enum import SmsSendStatusEnum
from module_system.framework.sms.client.providers.aliyun_sms_client import AliyunSmsClient
from module_system.framework.sms.enums.sms_template_audit_status_enum import (
    SmsTemplateAuditStatusEnum,
)
from module_system.framework.sms.factory.sms_client_factory import SmsClientFactory
from module_system.framework.sms.model.sms_template_resp_dto import SmsTemplateRespDTO
from module_system.framework.sms.sms_callback_token import SmsCallbackToken
from module_system.mq.producer.sms.sms_producer import SmsProducer
from module_system.service.sms.bo.sms_receive_result_bo import SmsReceiveResultBO
from module_system.service.sms.sms_log_service import SmsLogService
from module_system.service.sms.sms_send_service import SmsSendService
from module_system.service.sms.sms_template_service import SmsTemplateService
from module_system.service.workload.system_workload_service import SystemWorkloadService
from module_system.spi.auth.system_public_request_context_provider import (
    SystemPublicRequestContextProvider,
)

pytestmark = pytest.mark.asyncio(loop_scope="module")


async def call(client, method, path, **kwargs):
    result = (await client.request(method, "/admin-api/system/" + path, **kwargs)).json()
    assert result["code"] == 0, result
    return result["data"]


@pytest.mark.unit
@pytest.mark.parametrize("channel_id", [1, 9223372036854775807])
async def test_callback_requires_one_signed_channel_before_entering_workload(channel_id):
    secret = SecretStr(uuid4().hex)
    token = SmsCallbackToken.create(secret, channel_id)
    assert SmsCallbackToken.verify(secret, token) == channel_id
    assert 67 <= len(token) <= 91
    entered = []

    @asynccontextmanager
    async def scope(capability):
        entered.append(capability)
        yield

    provider = SystemPublicRequestContextProvider()
    provider.settings = SimpleNamespace(sms_callback_token=secret)
    provider.workloads = SimpleNamespace(scope=scope)
    name = PublicContextConstants.SMS_CALLBACK
    (parameter,) = provider.parameters(name)
    assert parameter["name"] == "token" and parameter["schema"]["maxLength"] == 91
    payload, signature = token.split(".")
    other_payload = SmsCallbackToken.create(secret, 2).split(".")[0]
    for query in (
        "",
        f"token={token}&token={token}",
        f"token={token}&extra=1",
        f"token={other_payload}.{signature}",
        f"token={payload}.bad",
    ):
        request = Request({"type": "http", "query_string": query.encode()})
        with pytest.raises(SecurityException) as caught:
            async with provider.enter(request, name):
                pytest.fail("无效回执不得进入业务处理")
        assert caught.value.error_code is SecurityErrorCodes.INVALID
    assert entered == []
    request = Request({"type": "http", "query_string": f"token={token}".encode()})
    async with provider.enter(request, name):
        assert request.state.sms_callback_channel_id == channel_id
    assert entered == ["system.sms.send"]
    assert "sms_callback_channel_id" not in request.scope["state"]


@pytest_asyncio.fixture(scope="module", loop_scope="module")
async def channels(admin_client):
    rows = []
    with pytest.MonkeyPatch.context() as patch:
        patch.setattr(
            AliyunSmsClient,
            "get_sms_template",
            AsyncMock(
                return_value=SmsTemplateRespDTO(
                    id="approved", audit_status=SmsTemplateAuditStatusEnum.SUCCESS.code
                )
            ),
        )
        for label, code in (("A", "admin-reset-password"), ("B", "admin-sms-login")):
            channel = await call(
                admin_client,
                "POST",
                "sms/channel/create",
                json={
                    "signature": label,
                    "code": "ALIYUN",
                    "status": 1,
                    "apiKey": "test-account-" + label,
                    "apiSecret": "test-secret-" + label,
                },
            )
            payload = {
                "type": 1,
                "status": 1,
                "code": code,
                "name": label,
                "content": label + " {code}",
                "apiTemplateId": "approved-" + label,
                "channelId": channel,
            }
            template = await call(admin_client, "POST", "sms/template/create", json=payload)
            rows.append(
                {
                    "client": admin_client,
                    "channel": channel,
                    "template": template,
                    "payload": payload,
                }
            )
        yield rows


async def cached(system_app, row, *, write_marker):
    application, database = system_app.state.application_context, system_app.state.database
    with application.execution(), database.scope():
        async with application.container.get(SecurityService).authorized(
            row["client"].headers["Authorization"].removeprefix("Bearer "),
            RoutePolicy(realm=SecurityRealm.ACCOUNT),
        ):
            cache = application.container.get(CacheHandler)
            if write_marker:
                await cache.set(SystemCacheKeyConstants.SMS_TEMPLATE, "marker", row["channel"])
            template = await application.container.get(
                SmsTemplateService
            ).get_sms_template_by_code_from_cache(row["payload"]["code"])
            return template, await cache.get(SystemCacheKeyConstants.SMS_TEMPLATE, "marker")


async def test_template_codes_are_unique_across_channels(system_database, channels):
    first, second = channels
    client = first["client"]
    for row in channels:
        page = await call(
            client,
            "GET",
            "sms/template/page",
            params={"page": 1, "pageSize": 10, "channelId": row["channel"]},
        )
        assert [item["id"] for item in page["items"]] == [row["template"]]
        detail = await call(client, "GET", "sms/template/get", params={"id": row["template"]})
        assert detail["channelId"] == row["channel"]
        assert detail["code"] == row["payload"]["code"]
        channel = await call(client, "GET", "sms/channel/get", params={"id": row["channel"]})
        assert channel["signature"] == row["payload"]["name"]

    duplicate = {**second["payload"], "code": first["payload"]["code"]}
    for method, path, payload in (
        ("POST", "create", duplicate),
        ("PUT", "update", {**duplicate, "id": second["template"]}),
    ):
        result = await client.request(
            method, "/admin-api/system/sms/template/" + path, json=payload
        )
        assert result.json()["code"] == ErrorCodeConstants.SMS_TEMPLATE_CODE_DUPLICATE.code
    with system_database[2].cursor() as cursor:
        with pytest.raises(pymysql.err.IntegrityError) as duplicate_key:
            cursor.execute(
                "UPDATE system_sms_template SET code=%s WHERE id=%s",
                (first["payload"]["code"], second["template"]),
            )
        assert duplicate_key.value.args[0] == 1062
        with pytest.raises(pymysql.err.IntegrityError) as foreign_key:
            cursor.execute(
                "UPDATE system_sms_template SET channel_id=0 WHERE id=%s", (first["template"],)
            )
        assert foreign_key.value.args[0] == 1452
    temporary = {**first["payload"], "code": "reusable"}
    old = await call(first["client"], "POST", "sms/template/create", json=temporary)
    await call(first["client"], "DELETE", "sms/template/delete", params={"id": old})
    assert await call(first["client"], "POST", "sms/template/create", json=temporary) != old


async def test_template_cache_invalidation_reloads_both_channels(system_app, channels):
    first, second = channels
    for row in channels:
        value, _ = await cached(system_app, row, write_marker=True)
        assert value.id == int(row["template"])
    await call(
        first["client"],
        "PUT",
        "sms/template/update-status",
        json={"id": first["template"], "status": 0},
    )
    try:
        changed, marker = await cached(system_app, first, write_marker=False)
        assert changed.status == 0 and not marker.hit
        unchanged, marker = await cached(system_app, second, write_marker=False)
        assert unchanged.status == 1 and not marker.hit
    finally:
        await call(
            first["client"],
            "PUT",
            "sms/template/update-status",
            json={"id": first["template"], "status": 1},
        )


async def test_sms_recovery_binds_template_channel_and_account(system_app, channels, monkeypatch):
    outgoing = AsyncMock()
    monkeypatch.setattr(SmsProducer, "send_sms_message", outgoing)
    row = channels[0]
    suffix = str(int(uuid4().hex[:8], 16) % 100_000_000).zfill(8)
    mobile, other = "139" + suffix, "138" + suffix
    username = "recover" + uuid4().hex[:8]
    for phone in (mobile, other):
        await call(
            row["client"],
            "POST",
            "user/create",
            json={
                "username": username + phone[:3],
                "nickname": "SMS",
                "password": "Original123",
                "mobile": phone,
            },
        )
    async with AsyncClient(
        transport=ASGITransport(app=system_app, client=("127.0.0.171", 10000)),
        base_url="http://testserver",
    ) as client:
        target = {"channel": "sms", "mobile": mobile}
        assert await call(client, "POST", "auth/send-password-reset-code", json=target) == 4
        outgoing.assert_awaited_once()
        message = outgoing.await_args.args[0]
        assert message.channel_id == int(row["channel"])
        assert message.api_template_id == row["payload"]["apiTemplateId"]
        reset = {**target, "code": message.template_params["code"], "password": "Changed123"}
        denied = await client.post(
            "/admin-api/system/auth/reset-password", json={**reset, "mobile": other}
        )
        assert denied.json()["code"] == ErrorCodeConstants.AUTH_RESET_CODE_INVALID.code
        await call(client, "POST", "auth/reset-password", json=reset)
        login = await call(
            client,
            "POST",
            "auth/login",
            json={"username": username + mobile[:3], "password": reset["password"]},
        )
        assert login["accessToken"]


async def test_callback_is_bound_to_channel_and_log(
    system_app, system_database, channels, monkeypatch
):
    monkeypatch.setattr(SmsProducer, "send_sms_message", AsyncMock())
    urls = []
    logs = []
    for row in channels:
        urls.append(
            await call(
                row["client"], "GET", "sms/channel/callback-url", params={"id": row["channel"]}
            )
        )
        assert set(URL(urls[-1]).params) == {"token"}
        logs.append(
            await call(
                row["client"],
                "POST",
                "sms/template/send-sms",
                json={
                    "mobile": "13800138000",
                    "templateCode": row["payload"]["code"],
                    "templateParams": {"code": "1234"},
                },
            )
        )
    extra_channel = await call(
        channels[0]["client"],
        "POST",
        "sms/channel/create",
        json={
            "signature": "Other",
            "code": "ALIYUN",
            "status": 1,
            "apiKey": "test-other",
            "apiSecret": "test-other",
        },
    )
    extra_url = await call(
        channels[0]["client"], "GET", "sms/channel/callback-url", params={"id": extra_channel}
    )
    # 模拟进程刚启动，回执处理不能依赖之前发送时创建的客户端。
    with system_app.state.application_context.execution():
        factory = system_app.state.application_context.container.get(SmsClientFactory)
        await factory.close()
        factory.channel_id_clients.clear()

    def body(log_id):
        return [
            {
                "success": True,
                "err_code": "DELIVERED",
                "err_msg": "ok",
                "phone_number": "13800138000",
                "report_time": "2026-09-22T00:00:00",
                "biz_id": "test",
                "out_id": log_id,
            }
        ]

    async with AsyncClient(
        transport=ASGITransport(app=system_app), base_url="http://testserver"
    ) as client:
        tampered = URL(urls[0]).copy_set_param("channelId", channels[1]["channel"])
        assert (await client.post(tampered, json=body(logs[0]))).json()["code"] != 0
        token = URL(urls[0]).params["token"]
        invalid_token = token[:-1] + ("0" if token[-1] != "0" else "1")
        assert (
            await client.post(
                URL(urls[0]).copy_set_param("token", invalid_token), json=body(logs[0])
            )
        ).json()["code"] != 0
        assert (await client.post(urls[1], json=body(logs[0]))).json()["code"] != 0
        assert (await client.post(extra_url, json=body(logs[0]))).json()["code"] != 0
        for url, log_id in zip(urls, logs, strict=True):
            assert (await client.post(url, json=body(log_id))).json()["code"] == 0
            for change in ({"biz_id": "other"}, {"err_code": "OTHER"}):
                payload = body(log_id)
                payload[0].update(change)
                response = await client.post(url, json=payload)
                assert response.json()["code"] == GlobalErrorCodeConstants.CONFLICT.code
            assert (await client.post(url, json=body(log_id))).json()["code"] == 0
    missing_url = (
        await channels[0]["client"].get(
            "/admin-api/system/sms/channel/callback-url", params={"id": "9223372036854775807"}
        )
    ).json()
    assert missing_url["code"] == ErrorCodeConstants.SMS_CHANNEL_NOT_EXISTS.code
    with system_database[2].cursor() as cursor:
        cursor.execute(
            "SELECT channel_id,receive_status,api_serial_no,api_receive_code "
            "FROM system_sms_log WHERE id IN (%s,%s) ORDER BY id",
            logs,
        )
        assert cursor.fetchall() == tuple(
            (int(row["channel"]), 10, "test", "DELIVERED") for row in channels
        )


@pytest.mark.parametrize(
    "two_logs, other, conflict",
    [(False, "A", False), (False, "B", True), (True, "A", True), (True, "a", False)],
)
async def test_concurrent_sms_callbacks_recheck_serial_under_mysql_lock(
    system_app, system_database, channels, monkeypatch, two_logs, other, conflict
):
    """同一日志补录或不同日志首次绑定，后取得锁的回调按最新归属判定。"""
    monkeypatch.setattr(SmsProducer, "send_sms_message", AsyncMock())
    row = channels[0]

    async def create_log():
        return await call(
            row["client"],
            "POST",
            "sms/template/send-sms",
            json={
                "mobile": "13800138000",
                "templateCode": row["payload"]["code"],
                "templateParams": {"code": "1234"},
            },
        )

    async with (
        asyncio.timeout(30),
        AsyncClient(
            transport=ASGITransport(app=system_app), base_url="http://testserver"
        ) as client,
    ):
        url = await call(
            row["client"], "GET", "sms/channel/callback-url", params={"id": row["channel"]}
        )
        first = await create_log()
        second = await create_log() if two_logs else first
        serials = (f"A-{first}", f"{other}-{first}")
        receipt = {
            "out_id": first,
            "success": True,
            "err_code": "DELIVERED",
            "report_time": "2026-12-15 10:30:00",
        }
        if not two_logs:
            assert (await client.post(url, json=[receipt])).json()["code"] == 0
        barrier = asyncio.Barrier(2)
        locked_serials = []
        read = SmsLogMapper.select_list_by_receive_locator

        async def read_together(self, **kwargs):
            await barrier.wait()
            rows = await read(self, **kwargs)
            locked_serials.append([item.api_serial_no for item in rows])
            return rows

        monkeypatch.setattr(SmsLogMapper, "select_list_by_receive_locator", read_together)

        async def replay(key, serial):
            body = receipt | {
                "out_id": key,
                "biz_id": serial,
                "report_time": "2026-12-15 11:30:00",
            }
            return (await client.post(url, json=[body])).json()["code"]

        codes = await asyncio.gather(replay(first, serials[0]), replay(second, serials[1]))
        if conflict:
            assert codes.count(0) == 1
            assert codes.count(GlobalErrorCodeConstants.CONFLICT.code) == 1
        else:
            assert codes == [0, 0]
        winner = serials[codes.index(0)]
        assert locked_serials[0] == [None]
        if not two_logs:
            assert locked_serials[1] == [winner]
        elif other == "A":
            assert len(locked_serials[1]) == 2
            assert set(locked_serials[1]) == {None, winner}
        else:
            assert locked_serials[1] == [None]
        with system_database[2].cursor() as cursor:
            cursor.execute(
                "SELECT id,api_serial_no,receive_status,api_receive_code,receive_time "
                "FROM system_sms_log WHERE id IN (%s,%s) AND channel_id=%s",
                (first, second, row["channel"]),
            )
            saved = {key: values for key, *values in cursor.fetchall()}
        for index, key in enumerate((first, second)):
            if two_logs and codes[index] != 0:
                assert saved[int(key)] == [None, SmsReceiveStatusEnum.INIT.code, None, None]
            else:
                assert saved[int(key)] == [
                    serials[index] if two_logs else winner,
                    SmsReceiveStatusEnum.SUCCESS.code,
                    "DELIVERED",
                    datetime(2026, 12, 15, 11 if two_logs else 10, 30),
                ]


@pytest.mark.parametrize(
    "receipt_first, serial",
    [(True, "A"), (True, "B"), (True, "a"), (True, None), (False, "A")],
)
async def test_sms_settlement_checks_serial_exactly_on_mysql(
    system_app, channels, monkeypatch, receipt_first, serial
):
    """在实际短信表的排序规则下，流水大小写不同也必须待核。"""
    published = AsyncMock()
    monkeypatch.setattr(SmsProducer, "send_sms_message", published)
    row = channels[0]
    async with asyncio.timeout(30):
        await call(
            row["client"],
            "POST",
            "sms/template/send-sms",
            json={
                "mobile": "13800138000",
                "templateCode": row["payload"]["code"],
                "templateParams": {"code": "1234"},
            },
        )
        message = published.await_args.args[0]
        receipt = SmsReceiveResultBO(
            id=message.log_id,
            channel_id=message.channel_id,
            api_serial_no=f"A-{message.log_id}",
            success=True,
            receive_time=datetime(2026, 12, 15, 10, 30),
            api_receive_code="DELIVERED",
        )
        application = system_app.state.application_context
        with application.execution(), system_app.state.database.scope():
            logs = application.container.get(SmsLogService)
            sender = application.container.get(SmsSendService)

            async def respond(*args, on_request_started):
                await on_request_started()
                if receipt_first:
                    await logs.update_sms_receive_result(receipt)
                return {
                    "Code": "OK",
                    "BizId": f"{serial}-{message.log_id}" if serial is not None else None,
                }

            request = AsyncMock(side_effect=respond)
            monkeypatch.setattr(AliyunSmsClient, "request", request)
            async with application.container.get(SystemWorkloadService).scope("system.sms.send"):
                if serial in ("B", "a"):
                    with pytest.raises(MessageResultUnknown):
                        await sender.do_send_sms(message)
                    with pytest.raises(MessageResultUnknown):
                        await sender.do_send_sms(message)
                    expected = SmsSendStatusEnum.SENDING.code
                else:
                    await sender.do_send_sms(message)
                    if not receipt_first:
                        await logs.update_sms_receive_result(receipt)
                    expected = SmsSendStatusEnum.SUCCESS.code
                saved = await logs.get_sms_log(message.log_id)
                assert saved.send_status == expected
                assert saved.api_serial_no == receipt.api_serial_no
                assert saved.receive_status == SmsReceiveStatusEnum.SUCCESS.code
                assert saved.api_receive_code == receipt.api_receive_code
                assert saved.receive_time == receipt.receive_time
                request.assert_awaited_once()


async def test_sms_management_rejects_unprivileged_account(system_app, admin_client, channels):
    row = channels[0]
    channel_id = {"id": row["channel"]}
    template_id = {"id": row["template"]}
    channel = await call(admin_client, "GET", "sms/channel/get", params=channel_id)
    template = await call(admin_client, "GET", "sms/template/get", params=template_id)
    assert channel["id"] == row["channel"] and template["id"] == row["template"]
    suffix = uuid4().hex[:10]
    credentials = {"username": "sms" + suffix, "password": "FlowPass123!"}
    await call(admin_client, "POST", "user/create", json={**credentials, "nickname": "Operator"})
    new_template = {**row["payload"], "code": "sms-" + suffix}
    changed_template = {**row["payload"], **template_id, "name": "Changed"}
    async with AsyncClient(
        transport=ASGITransport(app=system_app), base_url="http://testserver"
    ) as user:
        login = await call(user, "POST", "auth/login", json=credentials)
        user.headers["Authorization"] = "Bearer " + login["accessToken"]
        info = await call(user, "GET", "auth/get-permission-info")
        assert "*:*:*" not in info["permissions"]
        assert not any(code.startswith("system:sms:") for code in info["permissions"])

        for method, path, options in (
            ("GET", "channel/get", {"params": channel_id}),
            ("PUT", "channel/update-status", {"json": {**channel_id, "status": 0}}),
            ("GET", "template/get", {"params": template_id}),
            ("POST", "template/create", {"json": new_template}),
            ("PUT", "template/update", {"json": changed_template}),
            ("DELETE", "template/delete", {"params": template_id}),
        ):
            response = await user.request(method, "/admin-api/system/sms/" + path, **options)
            assert response.json()["code"] == SecurityErrorCodes.DENIED.code, path

    assert await call(admin_client, "GET", "sms/channel/get", params=channel_id) == channel
    assert await call(admin_client, "GET", "sms/template/get", params=template_id) == template
    page = await call(
        admin_client,
        "GET",
        "sms/template/page",
        params={"code": new_template["code"], "page": 1, "pageSize": 10},
    )
    assert page["items"] == []
