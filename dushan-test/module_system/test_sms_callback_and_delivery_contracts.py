from __future__ import annotations

import asyncio
import json
import time
from contextlib import asynccontextmanager
from datetime import datetime, timezone
from inspect import unwrap
from types import SimpleNamespace
from unittest.mock import AsyncMock, Mock
from urllib.parse import urlencode

import httpx
import pytest
from fastapi import Request
from pydantic import ValidationError
from sqlalchemy import create_engine, select
from sqlalchemy.dialects import mysql
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from framework.common.enums import ApplicationEnvironmentEnum, StatusEnum
from framework.common.exception import (
    GlobalErrorCodeConstants,
    IllegalArgumentException,
    ServiceException,
)
from framework.starter_security.public import SecurityErrorCodes, SecurityException
from module_system.api.sms.dto.code.sms_code_send_req_dto import SmsCodeSendReqDTO
from module_system.api.sms.dto.code.sms_code_use_req_dto import SmsCodeUseReqDTO
from module_system.controller.admin.sms.sms_callback_controller import SmsCallbackController
from module_system.controller.admin.sms.sms_template_controller import SmsTemplateController
from module_system.controller.admin.sms.vo.template.sms_template_send_req_vo import (
    SmsTemplateSendReqVO,
)
from module_system.dal.dataobject.mail.mail_account_do import MailAccountDO
from module_system.dal.dataobject.mail.mail_template_do import MailTemplateDO
from module_system.dal.dataobject.notification.notice_log_do import NoticeLogDO
from module_system.dal.dataobject.sms.sms_channel_do import SmsChannelDO
from module_system.dal.dataobject.sms.sms_code_do import SmsCodeDO
from module_system.dal.dataobject.sms.sms_log_do import SmsLogDO
from module_system.dal.dataobject.sms.sms_template_do import SmsTemplateDO
from module_system.dal.mapper.sms.sms_log_mapper import SmsLogMapper
from module_system.definitions.constants.error_code_constants import ErrorCodeConstants
from module_system.definitions.enums.sms.sms_receive_status_enum import SmsReceiveStatusEnum
from module_system.definitions.enums.sms.sms_scene_enum import SmsSceneEnum
from module_system.framework.sms.client.abstract_sms_client import AbstractSmsClient
from module_system.framework.sms.client.providers.aliyun_sms_client import AliyunSmsClient
from module_system.framework.sms.client.providers.huawei_sms_client import HuaweiSmsClient
from module_system.framework.sms.client.providers.qiniu_sms_client import QiniuSmsClient
from module_system.framework.sms.client.providers.tencent_sms_client import TencentSmsClient
from module_system.framework.sms.enums.sms_channel_enum import SmsChannelEnum
from module_system.framework.sms.factory.sms_client_factory_impl import SmsClientFactoryImpl
from module_system.framework.sms.model.sms_channel_properties import SmsChannelProperties
from module_system.framework.sms.sms_result_classifier import ALLOWED_SMS_RECEIVE_MESSAGES
from module_system.service.sms.bo.sms_receive_result_bo import SmsReceiveResultBO
from module_system.service.sms.bo.sms_send_bo import SmsSendBO
from module_system.service.sms.sms_log_service_impl import SmsLogServiceImpl
from module_system.service.sms.sms_send_service_impl import SmsSendServiceImpl
from module_system.service.sms.sms_template_service_impl import SmsTemplateServiceImpl

pytestmark = pytest.mark.unit


class _DummyRateLimitedClient(AbstractSmsClient):
    RATE_LIMIT_MAX_REQUESTS = 2
    RATE_LIMIT_WINDOW_SECONDS = 0.08

    async def send_sms(self, *args, **kwargs):
        raise NotImplementedError

    async def parse_sms_receive_status(self, text: str):
        return []

    async def get_sms_template(self, api_template_id: str):
        return None


def _props(code: str, api_key: str = "ak", api_secret: str = "sk") -> SmsChannelProperties:
    return SmsChannelProperties(
        id=1, signature="渡山", code=code, api_key=api_key, api_secret=api_secret
    )


def test_sms_code_do_and_dtos_support_full_ipv6_and_reject_invalid_ip():
    """SmsCodeDO.create_ip 支持完整 45 位 IPv6，收发 DTO 拒绝畸形 IP 文本。"""
    assert SmsCodeDO.__table__.columns["create_ip"].type.length >= 64
    full_ipv6 = "2001:0db8:85a3:0000:0000:8a2e:0370:7334"
    v4_mapped_v6 = "0000:0000:0000:0000:0000:ffff:192.168.100.228"
    for ip_val in (full_ipv6, v4_mapped_v6, "127.0.0.1"):
        send_dto = SmsCodeSendReqDTO(
            mobile="13800138000", scene=SmsSceneEnum.ADMIN_MEMBER_LOGIN.code, create_ip=ip_val
        )
        use_dto = SmsCodeUseReqDTO(
            mobile="13800138000",
            scene=SmsSceneEnum.ADMIN_MEMBER_LOGIN.code,
            code="1234",
            used_ip=ip_val,
        )
        assert send_dto.create_ip == ip_val
        assert use_dto.used_ip == ip_val

    for bad_ip in ("not-an-ip", "999.999.999.999", "127.0.0.1;drop"):
        with pytest.raises(ValidationError):
            SmsCodeSendReqDTO(
                mobile="13800138000", scene=SmsSceneEnum.ADMIN_MEMBER_LOGIN.code, create_ip=bad_ip
            )
        with pytest.raises(ValidationError):
            SmsCodeUseReqDTO(
                mobile="13800138000",
                scene=SmsSceneEnum.ADMIN_MEMBER_LOGIN.code,
                code="1234",
                used_ip=bad_ip,
            )


async def test_sms_callback_controller_rejects_invalid_utf8_and_empty_body():
    """短信回调入口拒绝非 UTF-8 字节流和空请求体。"""
    sender = SimpleNamespace(receive_sms_status=AsyncMock())
    for raw_body in (b"\xff\xfe", b"", b"   "):

        async def _receive(data=raw_body):
            return {"type": "http.request", "body": data, "more_body": False}

        request = Request({"type": "http", "headers": []}, receive=_receive)
        request.state.sms_callback_channel_id = 1
        with pytest.raises(IllegalArgumentException):
            await SmsCallbackController.receive_sms_status(request=request, sms_send_service=sender)
    sender.receive_sms_status.assert_not_awaited()


@pytest.mark.parametrize(
    "payload",
    [
        "not-json",
        "[]",
        "[123]",
        json.dumps([{"report_time": "2026-12-13 10:00:00", "out_id": "1"}]),
        json.dumps([{"success": "true", "report_time": "2026-12-13 10:00:00", "out_id": "1"}]),
        json.dumps([{"success": True, "out_id": "1"}]),
        json.dumps([{"success": True, "report_time": "bad-time", "out_id": "1"}]),
        json.dumps([{"success": True, "report_time": "2026-12-13 10:00:00"}]),
        json.dumps([{"success": True, "report_time": "2026-12-13 10:00:00", "out_id": "abc"}]),
    ],
)
async def test_aliyun_callback_rejects_malformed_or_missing_required_fields(payload):
    """阿里云回执缺少或非法 success / report_time / out_id 时在适配器立即报错。"""
    client = AliyunSmsClient(_props("ALIYUN"))
    try:
        with pytest.raises(IllegalArgumentException):
            await client.parse_sms_receive_status(payload)
    finally:
        await client.http_client.aclose()


async def test_aliyun_template_query_distinguishes_not_found_from_protocol_or_auth_error():
    """阿里云模板查询仅对明确不存在码返回 None，缺 Code 或鉴权/系统错误直接抛异常。"""
    client = AliyunSmsClient(_props("ALIYUN"))
    try:
        client.request = AsyncMock(return_value={"Code": "isv.SMS_TEMPLATE_ILLEGAL"})
        assert await client.get_sms_template("SMS_1") is None

        client.request = AsyncMock(return_value={"Message": "missing code"})
        with pytest.raises(RuntimeError):
            await client.get_sms_template("SMS_1")

        client.request = AsyncMock(return_value={"Code": "InvalidAccessKeyId.NotFound"})
        with pytest.raises(RuntimeError):
            await client.get_sms_template("SMS_1")
    finally:
        await client.http_client.aclose()


@pytest.mark.parametrize("provider", ["HUAWEI", "QINIU"])
@pytest.mark.parametrize(
    "invalid, terminal, expected",
    [
        ("UNKNOWN", "DELIVRD", SmsReceiveStatusEnum.SUCCESS),
        ("FAILED", "UNDELIV", SmsReceiveStatusEnum.FAILURE),
        ("EXP\u0131RED", "EXPIRED", SmsReceiveStatusEnum.FAILURE),
        ("DEL\u0131VRD", "DELETED", SmsReceiveStatusEnum.FAILURE),
        ("\u00a0REJECTD", "REJECTD", SmsReceiveStatusEnum.FAILURE),
    ],
)
async def test_unconfirmed_receipt_preserves_first_terminal_result(
    provider, invalid, terminal, expected
):
    """未知状态不能写库，同一日志和流水后续仍能收到真实终态。"""
    marker = "private receipt text 71"
    if provider == "HUAWEI":
        client = HuaweiSmsClient(_props(provider, api_key="ak sender"))

        def payload(status):
            return urlencode(
                {
                    "extend": "4",
                    "smsMsgId": "serial",
                    "updateTime": "2026-12-15T10:00:00Z",
                    "status": status,
                    "statusDesc": marker,
                }
            )

    else:
        client = QiniuSmsClient(_props(provider))

        def payload(status):
            return json.dumps(
                {
                    "user_data": "4",
                    "message_id": "serial",
                    "report_time": "2026-12-15 10:00:00",
                    "status": status,
                    "description": marker,
                    "err_code": 0,
                }
            )

    row = SmsLogDO(id=4, channel_id=1, receive_status=SmsReceiveStatusEnum.INIT.code)
    logs = SmsLogServiceImpl()
    logs.sms_log_mapper = SimpleNamespace(
        select_list_by_receive_locator=AsyncMock(return_value=[row]),
        update_by_condition=AsyncMock(return_value=1),
    )
    sender = SmsSendServiceImpl()
    sender._validate_sms_channel = AsyncMock(return_value=client.properties)
    sender.sms_client_factory = SimpleNamespace(create_or_update_sms_client=lambda _: client)
    sender.sms_log_service = SimpleNamespace(
        update_sms_receive_result=lambda req: unwrap(logs.update_sms_receive_result)(logs, req)
    )
    try:
        with pytest.raises(IllegalArgumentException) as error:
            await sender.receive_sms_status(1, payload(invalid))
        assert invalid not in str(error.value)
        assert marker not in str(error.value)
        logs.sms_log_mapper.select_list_by_receive_locator.assert_not_awaited()
        logs.sms_log_mapper.update_by_condition.assert_not_awaited()

        status = terminal if provider == "HUAWEI" else terminal.lower()
        await sender.receive_sms_status(1, payload(status))
        logs.sms_log_mapper.select_list_by_receive_locator.assert_awaited_once_with(
            channel_id=1, log_id=4, api_serial_no="serial"
        )
        logs.sms_log_mapper.update_by_condition.assert_awaited_once()
        values = logs.sms_log_mapper.update_by_condition.await_args.args[0]
        assert values["receive_status"] == expected.code
        assert values["api_receive_code"] == (terminal if provider == "HUAWEI" else "0")
        assert values["api_receive_msg"] in ALLOWED_SMS_RECEIVE_MESSAGES
        assert values["receive_time"] == datetime(2026, 12, 15, 10)
        assert values["api_serial_no"] == "serial"
        assert marker not in str(values)
    finally:
        await client.http_client.aclose()


async def test_qiniu_unknown_status_rejects_batch_before_any_receipt_write():
    client = QiniuSmsClient(_props("QINIU"))
    sender = SmsSendServiceImpl()
    sender._validate_sms_channel = AsyncMock(return_value=client.properties)
    sender.sms_client_factory = SimpleNamespace(create_or_update_sms_client=lambda _: client)
    sender.sms_log_service = SimpleNamespace(update_sms_receive_result=AsyncMock())
    receipt = {"status": "DELIVRD", "report_time": "2026-12-15 10:00:00", "user_data": "4"}
    try:
        body = json.dumps([receipt, receipt | {"user_data": "5", "status": "PENDING"}])
        with pytest.raises(IllegalArgumentException):
            await sender.receive_sms_status(1, body)
        sender.sms_log_service.update_sms_receive_result.assert_not_awaited()
    finally:
        await client.http_client.aclose()


async def test_huawei_callback_strict_validation_and_template_audit_not_implemented():
    """华为云回执拒绝缺失/畸形 status 与 updateTime；模板查询不再伪报通过而是报未实现。"""
    client = HuaweiSmsClient(_props("HUAWEI", api_key="ak sender"))
    try:
        for bad_body in (
            "updateTime=2026-12-13T10:00:00Z&extend=10",
            "status=DELIVRD&extend=10",
            "status=DELIVRD&updateTime=not-a-date&extend=10",
            "status=DELIVRD&updateTime=2026-12-13T10:00:00Z&extend=bad",
            "status=UNDELIV&updateTime=2026-12-13T10:00:00Z&smsMsgId=serial",
            "status=delivrd&updateTime=2026-12-13T10:00:00Z&extend=10",
            "status=&status=EXPIRED&updateTime=2026-12-13T10:00:00Z&extend=10",
            "status=DELIVRD&status=UNDELIV&updateTime=2026-12-13T10:00:00Z&extend=10",
        ):
            with pytest.raises(IllegalArgumentException):
                await client.parse_sms_receive_status(bad_body)

        with pytest.raises(NotImplementedError):
            await client.get_sms_template("tpl sender")
    finally:
        await client.http_client.aclose()


async def test_qiniu_client_strict_callback_template_audit_and_safe_http_error():
    """七牛云回执拒绝非法载荷并保留 0 错误码，模板查询拒绝未知审核态和 None 转串，HTTP 错不带原正文。"""
    client = QiniuSmsClient(_props("QINIU"))
    try:
        raw_resp = httpx.Response(
            status_code=502,
            text="<html>upstream secret gateway dump</html>",
            request=httpx.Request("GET", "https://sms.qiniuapi.com/v1/template/1"),
        )
        err = httpx.HTTPStatusError("bad gateway", request=raw_resp.request, response=raw_resp)
        payload = client._build_http_error_payload(err)
        assert payload["error"] == "HTTP_502"
        assert "upstream secret" not in json.dumps(payload)

        client.request = AsyncMock(
            return_value={"id": None, "template": None, "audit_status": "passed"}
        )
        tpl = await client.get_sms_template("t1")
        assert tpl.id is None
        assert tpl.content is None

        client.request = AsyncMock(
            return_value={"id": "t1", "template": "x", "audit_status": "mystery"}
        )
        with pytest.raises(ValueError):
            await client.get_sms_template("t1")

        for bad_callback in (
            "{bad-json",
            "[]",
            json.dumps(["not-dict"]),
            json.dumps([{"report_time": "2026-12-13 10:00:00", "user_data": "10"}]),
            json.dumps({"status": False, "report_time": "2026-12-13 10:00:00", "user_data": "10"}),
            json.dumps(
                {"status": "UNDELIV", "report_time": "2026-12-13 10:00:00", "message_id": "s"}
            ),
            json.dumps([{"status": "DELIVRD", "report_time": "bad", "user_data": "10"}]),
            json.dumps(
                [{"status": "DELIVRD", "report_time": "2026-12-13 10:00:00", "user_data": "bad"}]
            ),
        ):
            with pytest.raises(IllegalArgumentException):
                await client.parse_sms_receive_status(bad_callback)

        parsed = await client.parse_sms_receive_status(
            json.dumps(
                {
                    "status": "DELIVRD",
                    "err_code": 0,
                    "report_time": "2026-12-13 10:00:00",
                    "user_data": "42",
                    "message_id": "msg-42",
                }
            )
        )
        assert parsed[0].success is True
        assert parsed[0].error_code == "0"
        assert parsed[0].log_id == 42

        failed = await client.parse_sms_receive_status(
            json.dumps(
                {
                    "status": "eXpIrEd",
                    "err_code": "provider free text",
                    "report_time": "2026-12-13 10:00:00",
                    "user_data": "42",
                }
            )
        )
        assert failed[0].success is False
        assert failed[0].error_code == "UNCLASSIFIED_CODE"
        assert failed[0].error_msg in ALLOWED_SMS_RECEIVE_MESSAGES
    finally:
        await client.http_client.aclose()


async def test_tencent_callback_strict_validation_and_serial_no_delivery_update():
    """腾讯云回执严格校验 report_status/user_receive_time/sid，并通过 api_serial_no 匹配日志。"""
    client = TencentSmsClient(_props("TENCENT", api_key="sid 1400001"))
    try:
        for bad_payload in (
            json.dumps([{"user_receive_time": "2026-12-13 10:00:00", "sid": "s1"}]),
            json.dumps(
                [
                    {
                        "report_status": "UNKNOWN",
                        "user_receive_time": "2026-12-13 10:00:00",
                        "sid": "s1",
                    }
                ]
            ),
            json.dumps([{"report_status": "SUCCESS", "sid": "s1"}]),
            json.dumps([{"report_status": "SUCCESS", "user_receive_time": "2026-12-13 10:00:00"}]),
        ):
            with pytest.raises(IllegalArgumentException):
                await client.parse_sms_receive_status(bad_payload)

        valid = await client.parse_sms_receive_status(
            json.dumps(
                [
                    {
                        "report_status": "SUCCESS",
                        "errmsg": "DELIVRD",
                        "mobile": "13800138000",
                        "user_receive_time": "2026-12-13 10:00:00",
                        "sid": "tc-serial-9",
                    }
                ]
            )
        )
        assert valid[0].success is True
        assert valid[0].log_id is None
        assert valid[0].serial_no == "tc-serial-9"
    finally:
        await client.http_client.aclose()


async def test_sms_log_receive_update_enforces_terminal_state_idempotency_and_serial_lookup():
    """回执更新支持按 api_serial_no 匹配、同终态幂等、异终态拒绝覆盖并清洗超长控制字符。"""
    captured_values = []
    service = SmsLogServiceImpl()
    service.sms_log_mapper = SimpleNamespace(
        update_by_condition=AsyncMock(
            side_effect=lambda values, *conds: (captured_values.append((values, conds)), 1)[1]
        ),
        select_list_by_receive_locator=AsyncMock(
            return_value=[
                SmsLogDO(
                    id=9,
                    channel_id=7,
                    api_serial_no="tc-serial-9",
                    receive_status=SmsReceiveStatusEnum.INIT.code,
                )
            ]
        ),
    )

    # 1. 锁定流水对应的唯一记录后，按主键更新受控字段。
    await unwrap(SmsLogServiceImpl.update_sms_receive_result)(
        service,
        SmsReceiveResultBO(
            api_serial_no="tc-serial-9",
            channel_id=7,
            success=True,
            receive_time=datetime(2026, 12, 13, 10, 0, tzinfo=timezone.utc),
            api_receive_code="OK\r\n" + "X" * 100,
            api_receive_msg="msg\x00\n" + "Y" * 300,
        ),
    )
    service.sms_log_mapper.select_list_by_receive_locator.assert_awaited_once_with(
        channel_id=7, log_id=None, api_serial_no="tc-serial-9"
    )
    vals, conditions = captured_values[0]
    assert {cond.left.key: cond.right.value for cond in conditions} == {
        "id": 9,
        "channel_id": 7,
        "receive_status": SmsReceiveStatusEnum.INIT.code,
    }
    assert vals["api_receive_code"] == "UNCLASSIFIED_CODE"
    assert len(vals["api_receive_code"]) <= 63
    assert "\r" not in vals["api_receive_code"] and "\n" not in vals["api_receive_code"]
    assert "X" not in vals["api_receive_code"]
    assert vals["api_receive_msg"] == "短信已送达"
    assert len(vals["api_receive_msg"]) <= 255
    assert "\x00" not in vals["api_receive_msg"]
    assert "Y" not in vals["api_receive_msg"]
    assert vals["receive_time"].tzinfo is None

    # 2. 同终态重放幂等成功
    service.sms_log_mapper = SimpleNamespace(
        update_by_condition=AsyncMock(return_value=0),
        select_list_by_receive_locator=AsyncMock(
            return_value=[
                SmsLogDO(
                    id=1,
                    channel_id=7,
                    api_serial_no="serial-1",
                    receive_status=SmsReceiveStatusEnum.SUCCESS.code,
                    api_receive_code="OK",
                    receive_time=datetime(2026, 12, 12),
                )
            ]
        ),
    )
    await unwrap(SmsLogServiceImpl.update_sms_receive_result)(
        service,
        SmsReceiveResultBO(
            id=1,
            channel_id=7,
            api_serial_no=" serial-1 ",
            success=True,
            receive_time=datetime(2026, 12, 13, 10, 0),
            api_receive_code=" OK ",
            api_receive_msg="changed transport text",
        ),
    )
    service.sms_log_mapper.update_by_condition.assert_not_awaited()

    # 3. 异终态覆盖报 CONFLICT
    with pytest.raises(ServiceException) as conflict_exc:
        await unwrap(SmsLogServiceImpl.update_sms_receive_result)(
            service,
            SmsReceiveResultBO(
                id=1, channel_id=7, success=False, receive_time=datetime(2026, 12, 13, 10, 0)
            ),
        )
    assert conflict_exc.value.error_code == GlobalErrorCodeConstants.CONFLICT
    service.sms_log_mapper.update_by_condition.assert_not_awaited()

    # 4. 跨通道或不存在报 DENIED
    service.sms_log_mapper = SimpleNamespace(
        update_by_condition=AsyncMock(return_value=0),
        select_list_by_receive_locator=AsyncMock(return_value=[]),
    )
    with pytest.raises(SecurityException) as denied_exc:
        await unwrap(SmsLogServiceImpl.update_sms_receive_result)(
            service,
            SmsReceiveResultBO(
                id=1, channel_id=8, success=True, receive_time=datetime(2026, 12, 13, 10, 0)
            ),
        )
    assert denied_exc.value.error_code == SecurityErrorCodes.DENIED
    service.sms_log_mapper.update_by_condition.assert_not_awaited()


@pytest.mark.parametrize(
    "status, log_id, serial, code, affected",
    [
        (SmsReceiveStatusEnum.INIT, 1, "other", "BLACK", 1),
        (SmsReceiveStatusEnum.FAILURE, 1, "other", "BLACK", 0),
        (SmsReceiveStatusEnum.FAILURE, 1, "serial", "LIMIT", 0),
        (SmsReceiveStatusEnum.FAILURE, 1, None, None, 0),
        (SmsReceiveStatusEnum.FAILURE, None, "serial", "LIMIT", 0),
    ],
)
async def test_sms_receipt_conflicting_identity_or_code_never_writes(
    status, log_id, serial, code, affected
):
    """同为失败或同属受限分类也不能掩盖不同的业务码。"""
    row = SmsLogDO(
        id=1,
        channel_id=7,
        api_serial_no="serial",
        receive_status=status.code,
        api_receive_code="BLACK" if status is SmsReceiveStatusEnum.FAILURE else None,
    )
    service = SmsLogServiceImpl()
    service.sms_log_mapper = SimpleNamespace(
        select_list_by_receive_locator=AsyncMock(return_value=[row]),
        update_by_condition=AsyncMock(return_value=affected),
    )
    req = SmsReceiveResultBO(
        id=log_id,
        channel_id=7,
        api_serial_no=serial,
        success=False,
        receive_time=datetime(2026, 12, 13),
        api_receive_code=code,
    )
    with pytest.raises(ServiceException) as error:
        await unwrap(service.update_sms_receive_result)(service, req)
    assert error.value.error_code == GlobalErrorCodeConstants.CONFLICT
    service.sms_log_mapper.update_by_condition.assert_not_awaited()


async def test_sms_receipt_serial_must_be_unique_across_initial_and_terminal_rows():
    rows = [
        SmsLogDO(id=i, channel_id=7, api_serial_no="same", receive_status=status.code)
        for i, status in enumerate((SmsReceiveStatusEnum.INIT, SmsReceiveStatusEnum.SUCCESS), 1)
    ]
    service = SmsLogServiceImpl()
    service.sms_log_mapper = SimpleNamespace(
        select_list_by_receive_locator=AsyncMock(return_value=rows),
        update_by_condition=AsyncMock(return_value=1),
    )
    req = SmsReceiveResultBO(
        channel_id=7, api_serial_no="same", success=True, receive_time=datetime(2026, 12, 13)
    )
    with pytest.raises(ServiceException) as error:
        await unwrap(service.update_sms_receive_result)(service, req)
    assert error.value.error_code == GlobalErrorCodeConstants.CONFLICT
    service.sms_log_mapper.select_list_by_receive_locator.assert_awaited_once()
    service.sms_log_mapper.update_by_condition.assert_not_awaited()


@pytest.mark.parametrize("log_id", [None, 9])
async def test_sms_receipt_lookup_locks_at_most_two_rows_in_write_session(monkeypatch, log_id):
    mapper = SmsLogMapper()
    session = Mock(execute=AsyncMock())
    result = Mock()
    result.scalars.return_value.all.return_value = []
    session.execute.return_value = result

    @asynccontextmanager
    async def scope(*, for_write):
        assert for_write
        yield session

    monkeypatch.setattr(mapper, "_get_session_scope", scope)
    async with asyncio.timeout(5):
        await mapper.select_list_by_receive_locator(
            channel_id=7, log_id=log_id, api_serial_no="serial"
        )
    if log_id is not None:
        locked = session.execute.await_args_list[0].args[0]
        lock_sql = str(
            locked.compile(dialect=mysql.dialect(), compile_kwargs={"literal_binds": True})
        )
        assert "system_sms_channel.id = 7 FOR UPDATE" in lock_sql
    stmt = session.execute.await_args.args[0]
    sql = str(stmt.compile(dialect=mysql.dialect(), compile_kwargs={"literal_binds": True}))
    assert "LIMIT 2 FOR UPDATE" in sql
    assert "channel_id = 7" in sql
    assert "system_sms_log.api_serial_no = CAST('serial' AS BINARY)" in sql
    if log_id is not None:
        assert "channel_id = 7 AND (system_sms_log.id = 9 OR " in sql


def test_sms_receipt_serial_must_fit_the_log_without_truncation():
    values = dict(id=9, channel_id=7, success=True, receive_time=datetime(2026, 12, 13))
    serial = "S" * 255
    assert SmsReceiveResultBO(**values, api_serial_no=f" {serial} ").api_serial_no == serial
    with pytest.raises(ValidationError):
        SmsReceiveResultBO(**values, api_serial_no=serial + "1")


async def test_sms_receipt_lost_initial_state_is_a_conflict():
    service = SmsLogServiceImpl()
    row = SmsLogDO(id=1, channel_id=7, receive_status=SmsReceiveStatusEnum.INIT.code)
    service.sms_log_mapper = SimpleNamespace(
        select_list_by_receive_locator=AsyncMock(return_value=[row]),
        update_by_condition=AsyncMock(return_value=0),
    )
    req = SmsReceiveResultBO(id=1, channel_id=7, success=True, receive_time=datetime(2026, 12, 13))
    with pytest.raises(ServiceException) as error:
        await unwrap(service.update_sms_receive_result)(service, req)
    assert error.value.error_code == GlobalErrorCodeConstants.CONFLICT
    service.sms_log_mapper.update_by_condition.assert_awaited_once()


@pytest.mark.parametrize("initial_serial", [True, False])
async def test_sms_first_receipt_binds_missing_serial_and_replay_checks_business_fields(
    initial_serial,
):
    row = SmsLogDO(id=4, channel_id=7, receive_status=SmsReceiveStatusEnum.INIT.code)

    async def update(values, *conditions):
        for key, value in values.items():
            setattr(row, key, value)
        return 1

    service = SmsLogServiceImpl()
    service.sms_log_mapper = SimpleNamespace(
        select_list_by_receive_locator=AsyncMock(return_value=[row]),
        update_by_condition=AsyncMock(side_effect=update),
    )
    sender = SmsSendServiceImpl()
    sender._validate_sms_channel = AsyncMock(return_value=_props("ALIYUN"))
    client = AliyunSmsClient(_props("ALIYUN"))
    sender.sms_client_factory = SimpleNamespace(create_or_update_sms_client=lambda _: client)
    sender.sms_log_service = SimpleNamespace(
        update_sms_receive_result=lambda req: unwrap(service.update_sms_receive_result)(
            service, req
        )
    )
    receipt = {
        "out_id": "4",
        "biz_id": " serial ",
        "success": False,
        "err_code": " BLACK ",
        "report_time": "2026-12-13 10:00:00",
    }
    if not initial_serial:
        del receipt["biz_id"]
    try:
        await sender.receive_sms_status(7, json.dumps([receipt]))
        assert row.api_serial_no == ("serial" if initial_serial else None)
        assert row.api_receive_code == "BLACK"
        first_received = row.receive_time
        first_message = row.api_receive_msg
        receipt.update(
            biz_id=" serial ",
            report_time="2026-12-14 10:00:00",
            err_msg="updated",
            err_code="BLACK",
        )
        for change in ({"success": True}, {"err_code": "LIMIT"}):
            with pytest.raises(ServiceException) as error:
                await sender.receive_sms_status(7, json.dumps([receipt | change]))
            assert error.value.error_code == GlobalErrorCodeConstants.CONFLICT
        write = service.sms_log_mapper.update_by_condition
        write.assert_awaited_once()
        await sender.receive_sms_status(7, json.dumps([receipt]))
        assert row.api_serial_no == "serial"
        if not initial_serial:
            assert write.await_args.args[0] == {"api_serial_no": "serial"}
        await sender.receive_sms_status(7, json.dumps([receipt]))
        with pytest.raises(ServiceException) as error:
            await sender.receive_sms_status(7, json.dumps([receipt | {"biz_id": "other"}]))
        assert error.value.error_code == GlobalErrorCodeConstants.CONFLICT
        assert write.await_count == (1 if initial_serial else 2)
        assert row.receive_time == first_received
        assert row.api_receive_msg == first_message
        assert row.api_serial_no == "serial"
    finally:
        await client.http_client.aclose()


async def test_sms_duplicate_receipt_locators_are_rejected_before_lookup():
    aliyun = AliyunSmsClient(_props("ALIYUN"))
    huawei = HuaweiSmsClient(_props("HUAWEI", api_key="ak sender"))
    try:
        with pytest.raises(IllegalArgumentException):
            await aliyun.parse_sms_receive_status(
                '[{"out_id":"1","out_id":"2","success":true,"report_time":"2026-12-13 10:00:00"}]'
            )
        with pytest.raises(IllegalArgumentException):
            await huawei.parse_sms_receive_status(
                "extend=1&extend=2&status=DELIVRD&updateTime=2026-12-13T10:00:00Z"
            )
    finally:
        await aliyun.http_client.aclose()
        await huawei.http_client.aclose()


async def test_sms_template_test_send_rejects_disabled_template_and_channel():
    """管理端短信模板试发强制要求通道和模板均启用，禁止静默记 IGNORE 成功返回。"""
    captured_bo: list[SmsSendBO] = []
    mock_sender = SimpleNamespace(
        send_single_sms_to_admin=AsyncMock(side_effect=lambda bo: (captured_bo.append(bo), 1)[1])
    )
    await SmsTemplateController.send_sms(
        send_req_vo=SmsTemplateSendReqVO(
            mobile="13800138000", template_code="tpl-off", template_params={"code": "1234"}
        ),
        sms_send_service=mock_sender,
    )
    assert captured_bo[0].require_delivery is True

    disabled_tpl = SmsTemplateDO(
        id=1,
        code="tpl-off",
        type=2,
        status=StatusEnum.DISABLE.code,
        content="通知 {code}",
        params=["code"],
        api_template_id="API_1",
        channel_id=10,
        channel_code="ALIYUN",
    )
    enabled_channel = SmsChannelDO(id=10, code="ALIYUN", status=StatusEnum.ENABLE.code)
    impl = SmsSendServiceImpl()
    impl.environment = ApplicationEnvironmentEnum.PRODUCTION
    impl.sms_template_service = SimpleNamespace(
        get_sms_template_by_code=AsyncMock(return_value=disabled_tpl),
        format_sms_template_content=lambda text, params: text.format(**params),
    )
    impl.sms_channel_service = SimpleNamespace(
        get_sms_channel=AsyncMock(return_value=enabled_channel)
    )
    impl.sms_log_service = SimpleNamespace(create_sms_log=AsyncMock())
    impl.sms_producer = SimpleNamespace(send_sms_message=AsyncMock())
    impl.send_single_sms = lambda dispatch_bo: unwrap(SmsSendServiceImpl.send_single_sms)(
        impl, dispatch_bo
    )

    with pytest.raises(ServiceException) as tpl_exc:
        await impl.send_single_sms_to_admin(captured_bo[0])
    assert tpl_exc.value.error_code == ErrorCodeConstants.SMS_TEMPLATE_DISABLED
    impl.sms_log_service.create_sms_log.assert_not_awaited()
    impl.sms_producer.send_sms_message.assert_not_awaited()


async def test_sms_template_api_validation_sanitizes_provider_errors_and_surfaces_not_implemented():
    """模板校验对厂商错误脱敏并隔离异常类型，对不支持在线审核的厂商报 501，同时校验占位符语法。"""
    service = SmsTemplateServiceImpl()
    channel = SmsChannelDO(
        id=1,
        signature="渡山",
        code="ALIYUN",
        status=StatusEnum.ENABLE.code,
        api_key="ak",
        api_secret="sk",
    )
    service.sms_channel_service = SimpleNamespace(get_sms_channel=AsyncMock(return_value=channel))

    # 不支持在线查询 -> 501
    huawei_client = SimpleNamespace(
        get_sms_template=AsyncMock(side_effect=NotImplementedError("华为云不支持在线审核查询"))
    )
    service.sms_client_factory = SimpleNamespace(
        create_or_update_sms_client=lambda _props: huawei_client
    )
    with pytest.raises(ServiceException) as not_impl_exc:
        await service._validate_api_template(1, "tpl")
    assert not_impl_exc.value.error_code == GlobalErrorCodeConstants.NOT_IMPLEMENTED

    # 厂商网络/协议错误 -> 脱敏提示，不泄露内部密钥或 URL
    leaky_client = SimpleNamespace(
        get_sms_template=AsyncMock(side_effect=RuntimeError("https://secret-internal?ak=LEAK"))
    )
    service.sms_client_factory = SimpleNamespace(
        create_or_update_sms_client=lambda _props: leaky_client
    )
    with pytest.raises(ServiceException) as api_exc:
        await service._validate_api_template(1, "tpl")
    assert api_exc.value.error_code == ErrorCodeConstants.SMS_TEMPLATE_API_ERROR
    assert "LEAK" not in api_exc.value.msg

    # 占位符提取去重且拒绝非法语法
    assert service._parse_template_content_params("验证码 {code}，再次确认 {code} {{ok}}") == [
        "code"
    ]
    for bad in ("{unclosed", "lone }", "{}", "{0}", "{a.b}", "{a[0]}", "{code:04d}"):
        with pytest.raises(IllegalArgumentException):
            service._parse_template_content_params(bad)


async def test_rate_limiter_rechecks_window_under_concurrency_and_cleans_up_on_cancellation():
    """并发等待后在锁内重查滑动窗口不超发，等待期间被取消不占用令牌且锁保持可用。"""
    client = _DummyRateLimitedClient(_props("ALIYUN"))
    try:
        timestamps: list[float] = []

        async def worker():
            await client._acquire_rate_limit("burst")
            timestamps.append(time.monotonic())

        await asyncio.wait_for(asyncio.gather(*(worker() for _ in range(5))), timeout=5.0)
        assert len(timestamps) == 5
        timestamps.sort()
        window = client.RATE_LIMIT_WINDOW_SECONDS
        for i in range(len(timestamps) - 2):
            assert timestamps[i + 2] - timestamps[i] >= window * 0.85

        # 填满当前窗口后，发起一个等待任务并立即取消，取消不得增加令牌记录且不死锁
        client._rate_limit_timestamps.clear()
        await asyncio.wait_for(client._acquire_rate_limit("fill-1"), timeout=2.0)
        await asyncio.wait_for(client._acquire_rate_limit("fill-2"), timeout=2.0)
        waiter = asyncio.create_task(client._acquire_rate_limit("cancel-me"))
        await asyncio.sleep(0.01)
        waiter.cancel()
        with pytest.raises(asyncio.CancelledError):
            await asyncio.wait_for(waiter, timeout=2.0)
        assert len(client._rate_limit_timestamps) == 2
        assert not client._rate_limit_lock.locked()
    finally:
        await client.http_client.aclose()


def test_debug_channel_refuses_non_development_environment():
    """模拟调试短信渠道在非开发环境禁止实例化和外发。"""
    factory = SmsClientFactoryImpl()
    factory.environment = ApplicationEnvironmentEnum.PRODUCTION
    with pytest.raises(ServiceException) as exc_info:
        factory.create_or_update_sms_client(
            _props(SmsChannelEnum.DEBUG_DING_TALK.code, api_key="token", api_secret="secret")
        )
    assert exc_info.value.error_code == GlobalErrorCodeConstants.ERROR_CONFIGURATION


def test_sqlite_schema_persists_full_ipv6_notice_log_counters_and_mail_template_constraints():
    """在真实 SQLite 建表并验证 45 位 IPv6 读写、通知日志五项细分计数与邮件模板唯一/外键约束。"""
    engine = create_engine("sqlite:///:memory:")
    with engine.begin() as conn:
        conn.exec_driver_sql("PRAGMA foreign_keys = ON")
        SmsCodeDO.__table__.create(conn)
        NoticeLogDO.__table__.create(conn)
        MailAccountDO.__table__.create(conn)
        MailTemplateDO.__table__.create(conn)

    now = datetime(2026, 12, 13, 12, 0, 0)
    full_v6 = "0000:0000:0000:0000:0000:ffff:192.168.100.228"
    with Session(engine) as session:
        session.connection().exec_driver_sql("PRAGMA foreign_keys = ON")
        session.add(
            SmsCodeDO(
                id=1,
                mobile="13800138000",
                code_digest="d" * 64,
                code_salt="s" * 32,
                user_type=2,
                create_ip=full_v6,
                scene=1,
                expires_time=now,
                today_index=1,
                creator="1",
                updater="1",
                create_time=now,
                update_time=now,
                deleted=False,
            )
        )
        session.add(
            NoticeLogDO(
                id=2,
                notice_id=10,
                notice_title="细分统计",
                notice_type=1,
                push_target_type=1,
                push_channels=["INTERNAL", "MAIL"],
                total_count=4,
                success_count=3,
                fail_count=1,
                partial_fail_count=1,
                skipped_count=1,
                partial_skipped_count=1,
                unknown_count=0,
                final_delivered_count=2,
                push_status=2,
                creator="1",
                updater="1",
                create_time=now,
                update_time=now,
                deleted=False,
            )
        )
        session.add(
            MailAccountDO(
                id=101,
                mail="sender@example.test",
                username="sender",
                password="secret",
                host="smtp.example.test",
                port=465,
                ssl_enable=True,
                starttls_enable=False,
                creator="1",
                updater="1",
                create_time=now,
                update_time=now,
                deleted=False,
            )
        )
        session.flush()
        session.add(
            MailTemplateDO(
                id=201,
                name="告警模板",
                code="alert-tpl",
                account_id=101,
                nickname="系统",
                title="标题 {subject}",
                content="<p>{body}</p>",
                params=["subject", "body"],
                status=StatusEnum.ENABLE.code,
                creator="1",
                updater="1",
                create_time=now,
                update_time=now,
                deleted=False,
            )
        )
        session.commit()

        loaded_code = session.execute(select(SmsCodeDO).where(SmsCodeDO.id == 1)).scalar_one()
        assert loaded_code.create_ip == full_v6
        loaded_log = session.execute(select(NoticeLogDO).where(NoticeLogDO.id == 2)).scalar_one()
        assert (
            loaded_log.partial_fail_count,
            loaded_log.skipped_count,
            loaded_log.partial_skipped_count,
            loaded_log.unknown_count,
            loaded_log.final_delivered_count,
        ) == (1, 1, 1, 0, 2)

        # 缺失邮箱账号外键约束生效
        session.add(
            MailTemplateDO(
                id=202,
                name="孤儿模板",
                code="orphan-tpl",
                account_id=999999,
                nickname="系统",
                title="t",
                content="c",
                params=[],
                status=StatusEnum.ENABLE.code,
                creator="1",
                updater="1",
                create_time=now,
                update_time=now,
                deleted=False,
            )
        )
        with pytest.raises(IntegrityError):
            session.commit()
        session.rollback()

        # 有效模板 code 唯一约束生效
        session.connection().exec_driver_sql("PRAGMA foreign_keys = ON")
        session.add(
            MailTemplateDO(
                id=203,
                name="重复编码模板",
                code="alert-tpl",
                account_id=101,
                nickname="系统",
                title="t",
                content="c",
                params=[],
                status=StatusEnum.ENABLE.code,
                creator="1",
                updater="1",
                create_time=now,
                update_time=now,
                deleted=False,
            )
        )
        with pytest.raises(IntegrityError):
            session.commit()
        session.rollback()
    engine.dispose()


@pytest.mark.parametrize(
    ("provider", "payload"),
    [
        (
            "ALIYUN",
            json.dumps(
                [
                    {
                        "success": True,
                        "report_time": "2026-12-13 10:00:00",
                        "out_id": "10",
                        "err_code": 0,
                    }
                ]
            ),
        ),
        (
            "ALIYUN",
            json.dumps(
                [
                    {
                        "success": True,
                        "report_time": "2026-12-13 10:00:00",
                        "out_id": "10",
                        "err_msg": ["bad"],
                    }
                ]
            ),
        ),
        (
            "ALIYUN",
            json.dumps(
                [
                    {
                        "success": True,
                        "report_time": "2026-12-13 10:00:00",
                        "out_id": "10",
                        "phone_number": 13800138000,
                    }
                ]
            ),
        ),
        (
            "ALIYUN",
            json.dumps(
                [
                    {
                        "success": True,
                        "report_time": "2026-12-13 10:00:00",
                        "out_id": "10",
                        "biz_id": {"x": 1},
                    }
                ]
            ),
        ),
        (
            "TENCENT",
            json.dumps(
                [
                    {
                        "report_status": "SUCCESS",
                        "user_receive_time": "2026-12-13 10:00:00",
                        "sid": "s1",
                        "errmsg": 0,
                    }
                ]
            ),
        ),
        (
            "TENCENT",
            json.dumps(
                [
                    {
                        "report_status": "SUCCESS",
                        "user_receive_time": "2026-12-13 10:00:00",
                        "sid": "s1",
                        "description": False,
                    }
                ]
            ),
        ),
        (
            "TENCENT",
            json.dumps(
                [
                    {
                        "report_status": "SUCCESS",
                        "user_receive_time": "2026-12-13 10:00:00",
                        "sid": "s1",
                        "mobile": 13800138000,
                    }
                ]
            ),
        ),
        (
            "QINIU",
            json.dumps(
                {
                    "status": "DELIVRD",
                    "report_time": "2026-12-13 10:00:00",
                    "user_data": "10",
                    "message_id": 123,
                }
            ),
        ),
        (
            "QINIU",
            json.dumps(
                {
                    "status": "DELIVRD",
                    "report_time": "2026-12-13 10:00:00",
                    "user_data": "10",
                    "description": {"bad": 1},
                }
            ),
        ),
        (
            "QINIU",
            json.dumps(
                {
                    "status": "DELIVRD",
                    "report_time": "2026-12-13 10:00:00",
                    "user_data": "10",
                    "mobile": 13800138000,
                }
            ),
        ),
        (
            "QINIU",
            json.dumps(
                {
                    "status": "DELIVRD",
                    "report_time": "2026-12-13 10:00:00",
                    "user_data": "10",
                    "err_code": True,
                }
            ),
        ),
    ],
)
async def test_sms_callback_rejects_non_string_optional_fields_as_bad_request(provider, payload):
    """阿里、腾讯、七牛回执的可选字段收到非字符串 JSON 值时直接报 IllegalArgumentException，不落成 500。"""
    if provider == "ALIYUN":
        client = AliyunSmsClient(_props("ALIYUN"))
    elif provider == "TENCENT":
        client = TencentSmsClient(_props("TENCENT", api_key="sid 1400001"))
    else:
        client = QiniuSmsClient(_props("QINIU"))
    try:
        with pytest.raises(IllegalArgumentException):
            await client.parse_sms_receive_status(payload)
    finally:
        await client.http_client.aclose()


async def test_sms_send_and_callback_write_only_controlled_fields_without_provider_text(
    monkeypatch,
):
    """短信发送、HTTP 失败、各厂商回执及日志写回只保留受控分类与约束码，不含厂商错误原文。"""
    from loguru import logger
    from tencentcloud.common.exception.tencent_cloud_sdk_exception import TencentCloudSDKException

    from module_system.framework.notification.delivery.delivery_attempt import DeliveryAttempt
    from module_system.framework.notification.delivery.delivery_definite_failure import (
        DeliveryDefiniteFailure,
    )
    from module_system.framework.notification.delivery.delivery_uncertain_failure import (
        DeliveryUncertainFailure,
    )
    from module_system.framework.sms.client.providers import tencent_sms_client
    from module_system.framework.sms.client.providers.debug_ding_talk_sms_client import (
        DebugDingTalkSmsClient,
    )
    from module_system.service.notification.notification_delivery_service_impl import (
        NotificationDeliveryServiceImpl,
    )

    marker = "UNIQUE_SMS_NON_SENSITIVE_MARKER_7C4E"
    events: list[str] = []
    sink_id = logger.add(lambda msg: events.append(msg.record["message"]))
    try:
        # 1. AbstractSmsClient HTTP 错误诊断不含原始响应正文
        with pytest.raises(DeliveryDefiniteFailure) as err_400:
            AbstractSmsClient.raise_for_definite_http_failure(
                httpx.Response(
                    400,
                    request=httpx.Request("POST", "https://sms.invalid/send"),
                    text=f"raw 400 body {marker}",
                )
            )
        assert marker not in str(err_400.value)

        with pytest.raises(DeliveryUncertainFailure) as err_502:
            AbstractSmsClient.raise_for_definite_http_failure(
                httpx.Response(
                    502,
                    request=httpx.Request("POST", "https://sms.invalid/send"),
                    text=f"raw 502 body {marker}",
                )
            )
        assert marker not in str(err_502.value)

        # 2. 五个短信客户端发送响应与回执解析均不透传厂商原文
        aliyun = AliyunSmsClient(_props("ALIYUN"))
        huawei = HuaweiSmsClient(_props("HUAWEI", api_key="ak sender"))
        qiniu = QiniuSmsClient(_props("QINIU"))
        dingtalk = DebugDingTalkSmsClient(_props("DEBUG_DING_TALK"))
        tencent = TencentSmsClient(_props("TENCENT", api_key="ak 1400001"))
        try:
            aliyun.request = AsyncMock(
                return_value={"Code": "isv.MOBILE_NUMBER_ILLEGAL", "Message": f"aliyun {marker}"}
            )
            aliyun_send = await aliyun.send_sms(
                1, "13800138000", "T1", {}, on_request_started=AsyncMock()
            )
            assert aliyun_send.success is False
            assert marker not in (aliyun_send.api_msg or "")

            aliyun_cb = await aliyun.parse_sms_receive_status(
                json.dumps(
                    [
                        {
                            "success": False,
                            "err_code": "BLACK",
                            "err_msg": f"aliyun cb {marker}",
                            "report_time": "2026-12-15 10:00:00",
                            "out_id": "10",
                        }
                    ]
                )
            )
            assert marker not in (aliyun_cb[0].error_msg or "")

            huawei.request = AsyncMock(
                return_value={"code": "E000510", "description": f"huawei {marker}"}
            )
            huawei_send = await huawei.send_sms(
                1, "13800138000", "T1", {}, on_request_started=AsyncMock()
            )
            assert huawei_send.success is False
            assert marker not in (huawei_send.api_msg or "")

            huawei.request = AsyncMock(
                return_value={"code": "000000", "result": [{"status": "E200015"}]}
            )
            refused = await huawei.send_sms(
                1, "13800138000", "T1", {}, on_request_started=AsyncMock()
            )
            assert refused.success is False and refused.api_code == "E200015"

            huawei_cb = await huawei.parse_sms_receive_status(
                f"status=UNDELIV&statusDesc=huawei+{marker}&updateTime=2026-12-15T10:00:00Z&extend=10"
            )
            assert marker not in (huawei_cb[0].error_msg or "")

            qiniu_err_resp = httpx.Response(
                400,
                request=httpx.Request("GET", "https://sms.qiniuapi.com/v1/template/1"),
                json={"error": "bad_param", "message": f"qiniu http {marker}"},
            )
            qiniu_http_payload = qiniu._build_http_error_payload(
                httpx.HTTPStatusError(
                    "err", request=qiniu_err_resp.request, response=qiniu_err_resp
                )
            )
            assert marker not in json.dumps(qiniu_http_payload, ensure_ascii=False)

            qiniu.request = AsyncMock(
                return_value={"error": "bad_param", "message": f"qiniu send {marker}"}
            )
            qiniu_send = await qiniu.send_sms(
                1, "13800138000", "T1", {}, on_request_started=AsyncMock()
            )
            assert qiniu_send.success is False
            assert marker not in (qiniu_send.api_msg or "")

            qiniu_cb = await qiniu.parse_sms_receive_status(
                json.dumps(
                    {
                        "status": "REJECTD",
                        "err_code": "REJECT",
                        "description": f"qiniu cb {marker}",
                        "report_time": "2026-12-15 10:00:00",
                        "user_data": "10",
                    }
                )
            )
            assert qiniu_cb[0].success is False
            assert qiniu_cb[0].error_code == "REJECT"
            assert marker not in (qiniu_cb[0].error_msg or "")

            await dingtalk.http_client.aclose()
            dingtalk._http_client = httpx.AsyncClient(
                transport=httpx.MockTransport(
                    lambda req: httpx.Response(
                        200, request=req, json={"errcode": 310000, "errmsg": f"dingtalk {marker}"}
                    )
                )
            )
            ding_send = await dingtalk.send_sms(
                1, "13800138000", "T1", {}, on_request_started=AsyncMock()
            )
            assert ding_send.success is False
            assert ding_send.serial_no is None
            assert marker not in (ding_send.api_msg or "")

            class _RejectSdk:
                def __init__(self, *_args):
                    pass

                def SendSms(self, _req):
                    status = tencent_sms_client.models.SendStatus()
                    status.Code = "FailedOperation.PhoneNumberInBlacklist"
                    status.SerialNo = "s-1"
                    status.Message = f"tencent {marker}"
                    response = tencent_sms_client.models.SendSmsResponse()
                    response.RequestId = "req-1"
                    response.SendStatusSet = [status]
                    return response

            monkeypatch.setattr(tencent_sms_client.sms_client, "SmsClient", _RejectSdk)
            tc_send = await tencent.send_sms(
                1, "13800138000", "T1", {}, on_request_started=AsyncMock()
            )
            assert tc_send.success is False
            assert marker not in (tc_send.api_msg or "")

            class _SdkErr:
                def __init__(self, *_args):
                    pass

                def SendSms(self, _req):
                    raise TencentCloudSDKException(
                        "InvalidParameterValue.IncorrectPhoneNumber", f"sdk {marker}"
                    )

            monkeypatch.setattr(tencent_sms_client.sms_client, "SmsClient", _SdkErr)
            with pytest.raises(DeliveryDefiniteFailure) as tc_err:
                await tencent.send_sms(1, "13800138000", "T1", {}, on_request_started=AsyncMock())
            assert marker not in str(tc_err.value)

            def unknown_sdk_code(self, _req):
                raise TencentCloudSDKException("FailedOperation.NewStatus", marker)

            monkeypatch.setattr(_SdkErr, "SendSms", unknown_sdk_code)
            with pytest.raises(DeliveryUncertainFailure):
                await tencent.send_sms(1, "13800138000", "T1", {}, on_request_started=AsyncMock())

            tc_cb = await tencent.parse_sms_receive_status(
                json.dumps(
                    [
                        {
                            "report_status": "FAIL",
                            "errmsg": "BLACK",
                            "description": f"tencent cb {marker}",
                            "user_receive_time": "2026-12-15 10:00:00",
                            "sid": "tc-1",
                        }
                    ]
                )
            )
            assert marker not in (tc_cb[0].error_msg or "")
        finally:
            await aliyun.http_client.aclose()
            await huawei.http_client.aclose()
            await qiniu.http_client.aclose()
            await dingtalk.http_client.aclose()
            await tencent.http_client.aclose()

        # 回执说明和业务码不得保存厂商原文。
        log_service = SmsLogServiceImpl()
        write = AsyncMock(return_value=1)
        log_service.sms_log_mapper = SimpleNamespace(
            update_by_condition=write,
            select_list_by_receive_locator=AsyncMock(
                return_value=[
                    SmsLogDO(
                        id=12,
                        channel_id=1,
                        api_serial_no="ser-9",
                        receive_status=SmsReceiveStatusEnum.INIT.code,
                    )
                ]
            ),
        )
        await unwrap(SmsLogServiceImpl.update_sms_receive_result)(
            log_service,
            SmsReceiveResultBO(
                id=12,
                channel_id=1,
                success=False,
                receive_time=datetime(2026, 12, 15, 10, 0, tzinfo=timezone.utc),
                api_receive_code=f"bad recv {marker}",
                api_receive_msg=f"raw recv msg {marker}",
            ),
        )
        write.assert_awaited_once()
        written_receive = write.await_args.args[0]
        assert marker not in written_receive["api_receive_msg"]
        assert written_receive["api_receive_code"] == "UNCLASSIFIED_CODE"

        # 结算入口拒绝非受控分类文本。
        delivery_guard = NotificationDeliveryServiceImpl()
        with pytest.raises(ValueError):
            await delivery_guard._finish(
                "sms",
                12,
                DeliveryAttempt(claim_token="c"),
                send_status=20,
                api_send_msg=f"raw uncontrolled {marker}",
            )
    finally:
        logger.remove(sink_id)

    assert all(marker not in raw for raw in events), events
