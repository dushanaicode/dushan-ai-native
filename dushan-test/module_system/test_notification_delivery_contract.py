import asyncio
from contextlib import asynccontextmanager, nullcontext
from datetime import UTC, datetime, timedelta
from types import SimpleNamespace
from unittest.mock import AsyncMock, Mock

import pytest
from pydantic import SecretStr
from sqlalchemy.ext.asyncio import create_async_engine

from fixtures.config_factory import ConfigFactory
from framework.common.enums import ApplicationEnvironmentEnum, StatusEnum
from framework.common.exception import GlobalErrorCodeConstants, ServiceException
from framework.starter_database.public import (
    DatabaseErrorCodes,
    DatabaseException,
    DatabaseSettings,
    SessionProvider,
)
from framework.starter_di.context.application_context import ApplicationContext
from framework.starter_mq.public import MessageResultUnknown
from module_system.api.sms.dto.code.sms_code_send_req_dto import SmsCodeSendReqDTO
from module_system.dal.dataobject.sms.sms_channel_do import SmsChannelDO
from module_system.dal.dataobject.sms.sms_log_do import SmsLogDO
from module_system.dal.dataobject.sms.sms_template_do import SmsTemplateDO
from module_system.dal.mapper.sms.sms_log_mapper import SmsLogMapper
from module_system.definitions.enums.mail.mail_send_status_enum import MailSendStatusEnum
from module_system.definitions.enums.sms.sms_receive_status_enum import SmsReceiveStatusEnum
from module_system.definitions.enums.sms.sms_scene_enum import SmsSceneEnum
from module_system.definitions.enums.sms.sms_send_status_enum import SmsSendStatusEnum
from module_system.framework.notification.delivery.delivery_attempt import DeliveryAttempt
from module_system.framework.notification.delivery.delivery_cancelled import DeliveryCancelled
from module_system.framework.notification.delivery.delivery_definite_failure import (
    DeliveryDefiniteFailure,
)
from module_system.framework.notification.delivery.delivery_uncertain_failure import (
    DeliveryUncertainFailure,
)
from module_system.framework.sms.model.sms_channel_properties import SmsChannelProperties
from module_system.framework.sms.model.sms_send_resp_dto import SmsSendRespDTO
from module_system.framework.sms.sms_result_classifier import (
    SMS_RECEIVE_DELIVERED_MSG,
    SMS_SEND_ACCEPTED_MSG,
    SMS_SEND_REJECTED_MSG,
)
from module_system.mq.message.sms.sms_send_message import SmsSendMessage
from module_system.service.notification.notification_delivery_service_impl import (
    NotificationDeliveryServiceImpl,
)
from module_system.service.sms.bo.sms_receive_result_bo import SmsReceiveResultBO
from module_system.service.sms.sms_code_service_impl import SmsCodeServiceImpl
from module_system.service.sms.sms_log_service_impl import SmsLogServiceImpl
from module_system.service.sms.sms_send_service_impl import SmsSendServiceImpl
from module_system.service.sms.sms_template_service_impl import SmsTemplateServiceImpl

pytestmark = pytest.mark.unit


@pytest.fixture(
    params=[
        ("mail", MailSendStatusEnum, "send_exception"),
        ("sms", SmsSendStatusEnum, "api_send_msg"),
    ]
)
def delivery_case(request):
    """为两个渠道装配真实共享执行器及隔离持久化替身。"""
    kind, status, error_field = request.param
    delivery = NotificationDeliveryServiceImpl()
    attempt = DeliveryAttempt(claim_token="claim")
    delivery._claim = AsyncMock(return_value=attempt)
    delivery._started = AsyncMock()
    delivery._finish = AsyncMock()
    return delivery, attempt, kind, status, error_field


async def test_delivery_executes_and_settles_provider_result(delivery_case):
    """请求开始回调先于发送结果，渠道字段只在成功返回后结算。"""
    delivery, attempt, kind, status, _ = delivery_case

    async def send(started):
        """模拟完成网络边界并返回渠道结果。"""
        await started()
        delivery._started.assert_awaited_once_with(kind, 12, attempt)
        return "receipt"

    values = {"send_status": status.SUCCESS.code, "receipt": "receipt"}
    result_values = Mock(return_value=values)
    await delivery.execute(kind, 12, send=send, result_values=result_values)
    result_values.assert_called_once_with("receipt")
    delivery._finish.assert_awaited_once_with(kind, 12, attempt, **values)


async def test_terminal_delivery_does_not_resend(delivery_case):
    """已结算的消息跳过外发、回执转换和再次结算。"""
    delivery, _, kind, _, _ = delivery_case
    delivery._claim.return_value = None
    send = AsyncMock()
    result_values = Mock()
    await delivery.execute(kind, 12, send=send, result_values=result_values)
    send.assert_not_awaited()
    result_values.assert_not_called()
    delivery._finish.assert_not_awaited()


@pytest.mark.parametrize("state", ["SUCCESS", "IGNORE", "CANCELLED", "SENDING", "claimed"])
async def test_persistent_state_blocks_duplicate_send(delivery_case, state):
    """真实认领逻辑拒绝终态、结果未知和仍有效的并发认领。"""
    _, _, kind, status, _ = delivery_case
    entry = SimpleNamespace(
        send_status=status.INIT.code if state == "claimed" else getattr(status, state).code,
        send_claim_until=datetime.now(UTC).replace(tzinfo=None) + timedelta(minutes=1),
    )
    if kind == "sms":
        entry.receive_status = SmsReceiveStatusEnum.INIT.code
    session = SimpleNamespace(
        execute=AsyncMock(return_value=SimpleNamespace(scalar_one=lambda: entry))
    )

    @asynccontextmanager
    async def transaction(**kwargs):
        """提供记录读取替身，不连接数据库。"""
        yield session

    delivery = NotificationDeliveryServiceImpl()
    delivery.database = SimpleNamespace(transaction=transaction)
    send = AsyncMock()
    operation = delivery.execute(kind, 12, send=send, result_values=Mock())
    if state == "SENDING":
        with pytest.raises(MessageResultUnknown):
            await operation
    elif state == "claimed":
        with pytest.raises(DeliveryDefiniteFailure):
            await operation
    else:
        await operation
    send.assert_not_awaited()
    session.execute.assert_awaited_once()


@pytest.mark.parametrize("outcome", ["cancelled", "definite", "unknown"])
async def test_delivery_failure_classification(delivery_case, outcome):
    """取消、明确失败与请求后未知按各渠道字段持久化，保留异常因果。"""
    delivery, attempt, kind, status, error_field = delivery_case
    failure = {
        "cancelled": DeliveryCancelled("不再授权"),
        "definite": DeliveryDefiniteFailure("连接拒绝"),
        "unknown": DeliveryUncertainFailure("请求后断线"),
    }[outcome]

    async def send(started):
        """仅未知结果进入网络请求边界。"""
        if outcome == "unknown":
            await started()
        raise failure

    result_values = Mock()
    operation = delivery.execute(kind, 12, send=send, result_values=result_values)
    if outcome == "cancelled":
        await operation
        values = {"send_status": status.CANCELLED.code}
    elif outcome == "definite":
        with pytest.raises(DeliveryDefiniteFailure) as caught:
            await operation
        assert caught.value is failure
        values = {
            "send_status": status.FAILURE.code,
            error_field: "投递失败：无法连接服务端或被拒绝",
        }
    else:
        with pytest.raises(MessageResultUnknown) as caught:
            await operation
        assert caught.value.__cause__ is failure
        values = {
            "send_status": status.SENDING.code,
            error_field: "投递结果未知：请求已发出，但没有收到确认",
        }
    delivery._finish.assert_awaited_once_with(kind, 12, attempt, **values)
    result_values.assert_not_called()


@pytest.mark.parametrize("request_started", [False, True])
async def test_task_cancellation_preserves_recovery_state(delivery_case, request_started):
    """任务取消直接传播，不把在途投递结算成业务取消或失败。"""
    delivery, _, kind, _, _ = delivery_case

    async def send(started):
        """在指定网络边界模拟任务取消。"""
        if request_started:
            await started()
        raise asyncio.CancelledError()

    with pytest.raises(asyncio.CancelledError):
        await delivery.execute(kind, 12, send=send, result_values=Mock())
    delivery._finish.assert_not_awaited()
    assert delivery._started.await_count == int(request_started)


async def test_settlement_conflict_is_not_reclassified(delivery_case):
    """外发成功后 CAS 失败保持未知结果，不能再次覆盖结算。"""
    delivery, _, kind, status, _ = delivery_case
    failure = MessageResultUnknown("令牌已变化")
    delivery._finish.side_effect = failure
    with pytest.raises(MessageResultUnknown) as caught:
        await delivery.execute(
            kind,
            12,
            send=AsyncMock(return_value="receipt"),
            result_values=lambda result: {"send_status": status.SUCCESS.code},
        )
    assert caught.value is failure
    assert delivery._finish.await_count == 1


@pytest.mark.parametrize(
    "phase,error_type", [("_started", DeliveryCancelled), ("_finish", MessageResultUnknown)]
)
async def test_persistent_cas_rejects_lost_claim(phase, error_type):
    """数据库 CAS 未更新任何行时，网络边界和结算分别保留规定错误。"""
    session = SimpleNamespace(execute=AsyncMock(return_value=SimpleNamespace(rowcount=0)))

    @asynccontextmanager
    async def transaction(**kwargs):
        """为真实 SQL 构造提供无数据库的事务替身。"""
        assert kwargs == {"propagation": "requires_new"}
        yield session

    delivery = NotificationDeliveryServiceImpl()
    delivery.database = SimpleNamespace(transaction=transaction)
    attempt = DeliveryAttempt(claim_token="claim")
    with pytest.raises(error_type):
        await getattr(delivery, phase)("mail", 12, attempt)
    statement = session.execute.await_args.args[0]
    assert "send_claim_token" in str(statement.whereclause)
    assert "claim" in statement.compile().params.values()


async def test_sms_code_is_masked_in_log_and_delivered_in_message(monkeypatch):
    scene = SmsSceneEnum.ADMIN_MEMBER_LOGIN
    template = SmsTemplateDO(
        id=1,
        type=1,
        code=scene.template_code,
        status=StatusEnum.ENABLE.code,
        content="验证码 {code}",
        params=["code"],
        channel_id=2,
        channel_code="ALIYUN",
        api_template_id="login",
    )
    sender = SmsSendServiceImpl()
    sender.environment = ApplicationEnvironmentEnum.TEST
    sender.sms_template_service = SmsTemplateServiceImpl()
    sender.sms_template_service.get_sms_template_by_code = AsyncMock(return_value=template)
    sender.sms_channel_service = SimpleNamespace(
        get_sms_channel=AsyncMock(
            return_value=SimpleNamespace(status=StatusEnum.ENABLE.code, code="ALIYUN")
        )
    )
    sender.sms_log_service = SmsLogServiceImpl()
    insert = AsyncMock(side_effect=lambda row: setattr(row, "id", 10))
    sender.sms_log_service.sms_log_mapper = SimpleNamespace(insert=insert)
    sender.sms_producer = AsyncMock()

    service = SmsCodeServiceImpl()
    service.sender = sender
    service.database = SimpleNamespace(transaction=lambda **kwargs: nullcontext())
    monkeypatch.setattr(ApplicationContext, "lookup", lambda kind: service.database)
    service.locks = SimpleNamespace(with_lock=lambda *args, **kwargs: nullcontext())
    service.mapper = AsyncMock()
    service.mapper.select_last_by_mobile.return_value = None
    service.mapper.insert = AsyncMock(side_effect=lambda row: setattr(row, "id", 1))
    service.environment = ApplicationEnvironmentEnum.TEST
    service.system_settings = SimpleNamespace(message_signing_key=SecretStr("k" * 48))
    service.settings = SimpleNamespace(
        begin_code=1000,
        end_code=9999,
        expire_times=300,
        max_attempts=5,
        send_frequency=60,
        send_maximum_quantity_per_day=10,
        debug_enabled=False,
        debug_mobiles=(),
    )
    monkeypatch.setattr(service, "_normal_code", lambda: "1234")

    await service.send_sms_code(
        SmsCodeSendReqDTO(mobile="13800001004", scene=scene.code, create_ip="192.0.2.1")
    )
    insert.assert_awaited_once()
    sender.sms_producer.send_sms_message.assert_awaited_once()
    row = insert.await_args.args[0]
    message = sender.sms_producer.send_sms_message.await_args.args[0]
    assert (message.log_id, message.template_params) == (row.id, {"code": "1234"})
    assert (row.template_params, row.template_content) == ({"code": "******"}, "验证码 ******")


@pytest.mark.parametrize("enabled,accepted", [(True, True), (True, False), (False, True)])
async def test_sms_channel_result_and_disabled_channel(monkeypatch, enabled, accepted):
    """短信厂商结果映射完整，停用渠道在认领后取消且不触发网络请求。"""
    delivery = NotificationDeliveryServiceImpl()
    attempt = DeliveryAttempt(claim_token="claim")
    delivery._claim = AsyncMock(return_value=attempt)
    delivery._started = AsyncMock()
    delivery._finish = AsyncMock()
    result = SmsSendRespDTO(
        success=accepted,
        api_code="code",
        api_msg="message",
        api_request_id="request",
        serial_no="serial",
    )

    async def send_sms(*args, on_request_started):
        """模拟客户端发送前提交请求开始状态。"""
        await on_request_started()
        return result

    client = SimpleNamespace(send_sms=AsyncMock(side_effect=send_sms))
    service = SmsSendServiceImpl()
    service.environment = ApplicationEnvironmentEnum.TEST
    service.delivery = delivery
    channel = SimpleNamespace(
        status=StatusEnum.ENABLE.code if enabled else StatusEnum.DISABLE.code, code="ALIYUN"
    )
    service._validate_sms_channel = AsyncMock(return_value=channel)
    monkeypatch.setattr(SmsChannelProperties, "model_validate", Mock(return_value=channel))
    service.sms_client_factory = SimpleNamespace(
        create_or_update_sms_client=Mock(return_value=client)
    )
    await service.do_send_sms(
        SmsSendMessage(
            message_id="a" * 32,
            log_id=12,
            mobile="13800138000",
            channel_id=1,
            api_template_id="template",
        )
    )
    if enabled:
        delivery._started.assert_awaited_once_with("sms", 12, attempt)
        delivery._finish.assert_awaited_once_with(
            "sms",
            12,
            attempt,
            send_status=SmsSendStatusEnum.SUCCESS.code
            if accepted
            else SmsSendStatusEnum.FAILURE.code,
            api_send_code="code",
            api_send_msg=SMS_SEND_ACCEPTED_MSG if accepted else SMS_SEND_REJECTED_MSG,
            api_request_id="request",
            api_serial_no="serial",
        )
    else:
        client.send_sms.assert_not_awaited()
        delivery._started.assert_not_awaited()
        delivery._finish.assert_awaited_once_with(
            "sms", 12, attempt, send_status=SmsSendStatusEnum.CANCELLED.code
        )


def _make_mq_settlement_runtime(handler_instance):
    """构造离线内存 MQ 运行时，把真实 ConsumerRunner 接入投递编排结算。"""
    import base64
    import time

    from framework.starter_mq.config.mq_settings import MQSettings
    from framework.starter_mq.core.message_codec import MessageCodec
    from framework.starter_mq.definitions.enums.mq_backend import MQBackend

    cfg = MQSettings(
        reconnect_initial_seconds=1.0,
        reconnect_max_seconds=5.0,
        reconnect_alert_after=3,
        enabled=True,
        backend=MQBackend.REDIS,
        namespace="test-sms",
        cache_client="default",
        signing_secret=SecretStr("test-only-signing-secret-0123456789"),
        max_age_seconds=60,
        clock_skew_seconds=5.0,
        replay_retention_seconds=120,
        lease_seconds=5.0,
        renew_seconds=0.5,
        command_timeout_seconds=1.0,
        handler_timeout_seconds=5.0,
        shutdown_seconds=5.0,
        poll_seconds=0.1,
        concurrency=1,
        prefetch=1,
        max_consumers=4,
        max_concurrency=4,
        max_prefetch=4,
        max_message_bytes=65536,
        max_proof_bytes=4096,
        stream_max_length=100,
        retry_max_length=100,
        dead_letter_max_length=100,
        dead_letter_retention_seconds=3600,
        max_retry_delay_seconds=60.0,
        overrides={},
        unknown_override="fail",
        rabbit_url=None,
        rabbit_ca_file=None,
        kafka_bootstrap_servers=(),
        kafka_security_protocol="PLAINTEXT",
        kafka_sasl_mechanism=None,
        kafka_sasl_username=None,
        kafka_sasl_password=None,
        kafka_ca_file=None,
        kafka_cert_file=None,
        kafka_key_file=None,
        kafka_partitions=1,
        kafka_replication_factor=1,
        kafka_retention_bytes=1024,
        outbox_enabled=False,
        outbox_batch_size=10,
        outbox_max_attempts=3,
        outbox_lease_seconds=10.0,
        outbox_retry_seconds=1.0,
        outbox_retention_seconds=3600,
    )
    codec = MessageCodec(cfg)

    class _Span:
        def __enter__(self):
            return self

        def __exit__(self, *_exc):
            return False

        def set_status(self, _status):
            pass

    class _Replay:
        def __init__(self):
            self.records = {}
            self.lock_obj = SimpleNamespace(
                is_valid=True,
                release_required=True,
                acquire=AsyncMock(return_value=True),
                renew=AsyncMock(return_value=True),
                release=AsyncMock(),
            )

        def key(self, definition, envelope, *, instance):
            return f"replay:{definition.key}:{envelope.message_id}"

        def lock(self, _key):
            return self.lock_obj

        async def read(self, key):
            return self.records.get(key)

        async def write(self, key, _lock, values):
            self.records[key] = dict(values)

    recorded = []
    dead_letters = []
    retries = []

    async def run_workload_message(
        _proof, payload, callback, *args, audience, capability, domain=None, **kwargs
    ):
        return await callback(payload, *args, **kwargs)

    security = SimpleNamespace(
        context=SimpleNamespace(current=lambda: None, current_workload=lambda: object()),
        run_workload_message=AsyncMock(side_effect=run_workload_message),
        run_message=AsyncMock(),
    )
    instances = {type(handler_instance): handler_instance}

    async def run_isolated(fn):
        return await fn()

    async def append_record(record):
        recorded.append(record)

    async def call_op(awaitable):
        return await awaitable

    async def save_dlq(definition, body):
        dead_letters.append((definition, body))

    async def save_retry(definition, envelope, body):
        retries.append((definition, envelope, body))

    runtime = SimpleNamespace(
        settings=cfg,
        codec=codec,
        replay=_Replay(),
        instance="inst-sms-1",
        security=security,
        application=SimpleNamespace(
            container=SimpleNamespace(get=lambda key: instances[key]),
            tasks=SimpleNamespace(run_isolated=run_isolated),
        ),
        monitor=SimpleNamespace(
            span=lambda *args, **kwargs: _Span(),
            extract=lambda _headers: None,
        ),
        backend=SimpleNamespace(
            dead_letter=AsyncMock(side_effect=save_dlq),
            retry=AsyncMock(side_effect=save_retry),
        ),
        interceptors=(),
        records=SimpleNamespace(append=append_record),
        call=call_op,
        cancelling=0,
        completed=0,
        duplicates=0,
        rejected=0,
        observation_failures=0,
    )

    def make_delivery(definition, message: SmsSendMessage):
        from framework.starter_mq.model.message_envelope import MessageEnvelope

        now = time.time()
        payload = message.model_dump_json().encode()
        envelope = codec.sign(
            MessageEnvelope(
                version=1,
                message_id=message.message_id,
                destination=definition.destination,
                authority="workload",
                capability="system.sms.send",
                proof=base64.b64encode(b"proof").decode(),
                payload=base64.b64encode(payload).decode(),
                issued_at=now - 1,
                expires_at=now + 50,
                attempt=0,
                ready_at=now - 1,
                consumer_key=None,
                trace_headers={},
                signature="0" * 64,
            )
        )
        return SimpleNamespace(
            body=codec.encode(envelope),
            retry=False,
            acknowledge=AsyncMock(),
            release=AsyncMock(),
        )

    return runtime, recorded, dead_letters, retries, make_delivery


def _sms_log(channel_id, serial=None):
    return SmsLogDO(
        channel_id=channel_id,
        channel_code="ALIYUN",
        template_id=1,
        template_code="notice",
        template_type=2,
        template_content="notice",
        template_params={},
        mobile="13800138000",
        user_type=1,
        api_serial_no=serial,
    )


@asynccontextmanager
async def _sms_delivery_log(tmp_path, monkeypatch):
    """让发送和回执在独立事务中操作同一条短信日志。"""
    url = f"sqlite+aiosqlite:///{(tmp_path / 'delivery.sqlite').as_posix()}"
    schema = create_async_engine(url)
    try:
        async with schema.begin() as connection:
            await connection.run_sync(SmsChannelDO.__table__.create)
            await connection.run_sync(SmsLogDO.__table__.create)
            now = datetime.now(UTC).replace(tzinfo=None)
            await connection.execute(
                SmsChannelDO.__table__.insert().values(create_time=now, update_time=now),
                [{"id": i, "code": "ALIYUN", "signature": "测试", "api_key": "k"} for i in (1, 2)],
            )
    finally:
        await schema.dispose()

    config = ConfigFactory.values()["config"]["models"]["database"]
    config.update(
        enabled=True,
        id_strategy="database",
        health_check_enabled=False,
        sources=[dict(name="primary", url=url, role="primary", weight=100, pool=None, tls=None)],
    )
    database = SessionProvider(DatabaseSettings.model_validate(config))
    monkeypatch.setattr(ApplicationContext, "lookup", {SessionProvider: database}.__getitem__)
    logs = SmsLogServiceImpl()
    logs.sms_log_mapper = SmsLogMapper()
    logs.sms_log_mapper.session_provider = database
    delivery = NotificationDeliveryServiceImpl()
    delivery.database = database
    delivery.settings = SimpleNamespace(delivery_claim_lease_seconds=60)
    async with database.lifespan():
        with database.scope():
            row = await logs.sms_log_mapper.insert(_sms_log(1))
            yield delivery, logs, row.id


@pytest.mark.parametrize("case", ["other", "missing", "duplicate", "serial_only", "late"])
async def test_sms_receipt_rejects_mismatched_channel_locators_without_writing(
    tmp_path, monkeypatch, case
):
    """真实查询包含渠道内任一标识命中的行，不能把另一条日志的流水补给本行。"""
    async with (
        asyncio.timeout(10),
        _sms_delivery_log(tmp_path, monkeypatch) as (_, logs, key),
    ):
        mapper = logs.sms_log_mapper
        owner = await mapper.insert(_sms_log(1, "q"))
        log_id = key
        if case == "missing":
            log_id = owner.id + 1
        elif case in ("duplicate", "serial_only"):
            await mapper.insert(_sms_log(1, "q"))
            log_id = owner.id if case == "duplicate" else None
        receipt = SmsReceiveResultBO(
            id=log_id,
            channel_id=1,
            api_serial_no="q",
            success=True,
            receive_time=datetime(2026, 12, 15, 10, 30),
            api_receive_code="DELIVERED",
        )
        if case == "late":
            await logs.update_sms_receive_result(receipt.model_copy(update={"api_serial_no": None}))
        mapper.update_by_condition = AsyncMock(wraps=mapper.update_by_condition)
        with pytest.raises(ServiceException) as caught:
            await logs.update_sms_receive_result(receipt)
        assert caught.value.error_code == GlobalErrorCodeConstants.CONFLICT
        mapper.update_by_condition.assert_not_awaited()
        assert (await logs.get_sms_log(key)).api_serial_no is None
        assert (await logs.get_sms_log(owner.id)).receive_time is None


async def test_sms_receipt_matches_serial_case_and_channel_exactly(tmp_path, monkeypatch):
    async with (
        asyncio.timeout(10),
        _sms_delivery_log(tmp_path, monkeypatch) as (_, logs, key),
    ):
        upper = await logs.sms_log_mapper.insert(_sms_log(1, "Q"))
        other = await logs.sms_log_mapper.insert(_sms_log(2, "q"))
        receipt = SmsReceiveResultBO(
            id=key,
            channel_id=1,
            api_serial_no="q",
            success=True,
            receive_time=datetime(2026, 12, 15, 10, 30),
        )
        await logs.update_sms_receive_result(receipt)
        await logs.update_sms_receive_result(receipt.model_copy(update={"id": None}))
        assert (await logs.get_sms_log(key)).api_serial_no == "q"
        assert (await logs.get_sms_log(upper.id)).receive_time is None
        assert (await logs.get_sms_log(other.id)).receive_time is None


async def test_two_sms_logs_cannot_first_bind_the_same_serial(tmp_path, monkeypatch):
    """两个事务均查到自己的空日志后，同时尝试首次占用同一流水。"""
    async with (
        asyncio.timeout(10),
        _sms_delivery_log(tmp_path, monkeypatch) as (delivery, logs, key),
    ):
        other = await logs.sms_log_mapper.insert(_sms_log(1))
        keys = (key, other.id)
        read = logs.sms_log_mapper.select_list_by_receive_locator
        barrier = asyncio.Barrier(2)

        async def read_together(**kwargs):
            rows = await read(**kwargs)
            assert len(rows) == 1 and rows[0].api_serial_no is None
            await barrier.wait()
            return rows

        async def bind(log_id):
            with delivery.database.scope():
                await logs.update_sms_receive_result(
                    SmsReceiveResultBO(
                        id=log_id,
                        channel_id=1,
                        api_serial_no="shared",
                        success=True,
                        receive_time=datetime(2026, 12, 15, 10, 30),
                    )
                )

        with monkeypatch.context() as patch:
            patch.setattr(logs.sms_log_mapper, "select_list_by_receive_locator", read_together)
            results = await asyncio.gather(*(bind(k) for k in keys), return_exceptions=True)
        assert results.count(None) == 1, results
        winner = results.index(None)
        error = results[1 - winner]
        assert isinstance(error, ServiceException)
        assert error.error_code == GlobalErrorCodeConstants.CONFLICT
        assert (await logs.get_sms_log(keys[winner])).api_serial_no == "shared"
        loser = await logs.get_sms_log(keys[1 - winner])
        assert loser.api_serial_no is loser.receive_time is None
        assert loser.receive_status == SmsReceiveStatusEnum.INIT.code


@pytest.mark.parametrize("path", ["cancelled", "rejected"])
async def test_sms_terminal_receipt_blocks_late_cancellation_and_failure(
    tmp_path, monkeypatch, path
):
    """送达失败也是厂商已受理的证据，取消或失败均不能覆盖它。"""
    async with (
        asyncio.timeout(10),
        _sms_delivery_log(tmp_path, monkeypatch) as (delivery, logs, key),
    ):
        receipt = SmsReceiveResultBO(
            id=key,
            channel_id=1,
            api_serial_no="A",
            success=False,
            receive_time=datetime(2026, 12, 15, 10, 30),
            api_receive_code="BLACK",
        )

        async def send_sms(*args, on_request_started):
            if path == "rejected":
                await on_request_started()
            await logs.update_sms_receive_result(receipt)
            if path == "cancelled":
                raise DeliveryCancelled("短信渠道已停用")
            return SmsSendRespDTO(success=False, api_code="LIMIT")

        client = SimpleNamespace(send_sms=AsyncMock(side_effect=send_sms))
        consumer, message = _sms_consumer(delivery, client, key, monkeypatch)
        with pytest.raises(MessageResultUnknown):
            await consumer.sms_send_service.do_send_sms(message)
        client.send_sms.assert_awaited_once()
        row = await logs.get_sms_log(key)
        assert row.receive_status == SmsReceiveStatusEnum.FAILURE.code
        assert row.api_serial_no == receipt.api_serial_no
        expected = SmsSendStatusEnum.INIT if path == "cancelled" else SmsSendStatusEnum.SENDING
        assert row.send_status == expected.code
        assert row.send_time is None
        with pytest.raises(MessageResultUnknown):
            await delivery._claim("sms", key)


async def test_missing_sms_log_never_starts_a_request(tmp_path, monkeypatch):
    async with (
        asyncio.timeout(10),
        _sms_delivery_log(tmp_path, monkeypatch) as (delivery, logs, key),
    ):
        client = SimpleNamespace(send_sms=AsyncMock())
        consumer, message = _sms_consumer(delivery, client, key + 1, monkeypatch)
        assert await logs.get_sms_log(message.log_id) is None
        with pytest.raises(DatabaseException) as caught:
            await consumer.sms_send_service.do_send_sms(message)
        assert caught.value.error_code == DatabaseErrorCodes.PROGRAMMING_ERROR
        client.send_sms.assert_not_awaited()


@pytest.mark.parametrize("code", ["DELIVERED", None])
async def test_concurrent_receipts_bind_only_one_serial(tmp_path, monkeypatch, code):
    """让两笔独立事务都读到空流水，验证即使没有行锁也只能补录一次。"""
    async with (
        asyncio.timeout(10),
        _sms_delivery_log(tmp_path, monkeypatch) as (delivery, logs, key),
    ):
        receipt = SmsReceiveResultBO(
            id=key,
            channel_id=1,
            success=True,
            receive_time=datetime(2026, 12, 15, 10, 30),
            api_receive_code=code,
        )
        await logs.update_sms_receive_result(receipt)
        read = logs.sms_log_mapper.select_list_by_receive_locator
        barrier = asyncio.Barrier(2)

        async def read_together(**kwargs):
            rows = await read(**kwargs)
            assert rows[0].api_serial_no is None
            await barrier.wait()
            return rows

        async def bind(serial):
            with delivery.database.scope():
                await logs.update_sms_receive_result(
                    receipt.model_copy(
                        update={
                            "api_serial_no": serial,
                            "receive_time": receipt.receive_time + timedelta(minutes=1),
                        }
                    )
                )

        with monkeypatch.context() as patch:
            patch.setattr(logs.sms_log_mapper, "select_list_by_receive_locator", read_together)
            results = await asyncio.gather(bind("A"), bind("B"), return_exceptions=True)

        assert results.count(None) == 1, results
        winner = results.index(None)
        conflict = results[1 - winner]
        assert isinstance(conflict, ServiceException)
        assert conflict.error_code == GlobalErrorCodeConstants.CONFLICT
        row = await logs.get_sms_log(key)
        assert row.api_serial_no == ("A", "B")[winner]
        assert row.receive_time == receipt.receive_time
        assert row.receive_status == SmsReceiveStatusEnum.SUCCESS.code
        assert row.api_receive_code == code
        await bind(row.api_serial_no)
        with pytest.raises(ServiceException) as caught:
            await bind(("B", "A")[winner])
        assert caught.value.error_code == GlobalErrorCodeConstants.CONFLICT


def _sms_consumer(delivery, client, key, monkeypatch):
    from module_system.mq.consumer.sms.sms_send_consumer import SmsSendConsumer

    sender = SmsSendServiceImpl()
    sender.delivery = delivery
    channel = SimpleNamespace(status=StatusEnum.ENABLE.code, code="ALIYUN")
    sender._validate_sms_channel = AsyncMock(return_value=channel)
    monkeypatch.setattr(SmsChannelProperties, "model_validate", Mock(return_value=channel))
    sender.sms_client_factory = SimpleNamespace(create_or_update_sms_client=lambda _: client)
    consumer = SmsSendConsumer()
    consumer.sms_send_service = sender
    message = SmsSendMessage(
        message_id="e" * 32,
        log_id=key,
        mobile="13800138000",
        channel_id=1,
        api_template_id="notice",
    )
    return consumer, message


@pytest.mark.parametrize("accepted", [True, False])
async def test_sms_rejection_leaves_serial_free_for_next_attempt(tmp_path, monkeypatch, accepted):
    """拒绝携带的流水和自由文本不得落入受理流水或持久诊断。"""
    async with (
        asyncio.timeout(10),
        _sms_delivery_log(tmp_path, monkeypatch) as (delivery, logs, key),
    ):
        marker = "provider text SMS_UNTRUSTED_91"
        results = iter([(False, "A"), (accepted, "B")])

        async def send_sms(*args, on_request_started):
            await on_request_started()
            success, serial = next(results)
            return SmsSendRespDTO(
                success=success, serial_no=serial, api_code=marker, api_msg=marker
            )

        client = SimpleNamespace(send_sms=AsyncMock(side_effect=send_sms))
        consumer, message = _sms_consumer(delivery, client, key, monkeypatch)
        await consumer.sms_send_service.do_send_sms(message)
        first = await logs.get_sms_log(key)
        assert first.send_status == SmsSendStatusEnum.FAILURE.code
        assert first.api_serial_no is None
        assert first.api_send_code == "UNCLASSIFIED_CODE"
        assert first.api_send_msg == SMS_SEND_REJECTED_MSG
        assert first.api_request_id is None
        await consumer.sms_send_service.do_send_sms(message)
        row = await logs.get_sms_log(key)
        assert client.send_sms.await_count == 2
        assert row.send_status == (
            SmsSendStatusEnum.SUCCESS.code if accepted else SmsSendStatusEnum.FAILURE.code
        )
        assert row.api_serial_no == ("B" if accepted else None)
        assert row.api_send_code == "UNCLASSIFIED_CODE"
        assert row.api_send_msg == (SMS_SEND_ACCEPTED_MSG if accepted else SMS_SEND_REJECTED_MSG)
        assert row.api_request_id is None
        assert row.send_claim_token is row.send_claim_until is None


async def test_sms_success_cannot_bind_another_logs_serial(tmp_path, monkeypatch):
    async with (
        asyncio.timeout(10),
        _sms_delivery_log(tmp_path, monkeypatch) as (delivery, logs, key),
    ):
        owner = await logs.sms_log_mapper.insert(_sms_log(1, "q"))

        async def send_sms(*args, on_request_started):
            await on_request_started()
            return SmsSendRespDTO(success=True, serial_no="q", api_code="OK")

        client = SimpleNamespace(send_sms=AsyncMock(side_effect=send_sms))
        consumer, message = _sms_consumer(delivery, client, key, monkeypatch)
        with pytest.raises(MessageResultUnknown):
            await consumer.sms_send_service.do_send_sms(message)
        row = await logs.get_sms_log(key)
        assert row.api_serial_no is None
        assert row.send_status == SmsSendStatusEnum.SENDING.code
        assert (await logs.get_sms_log(owner.id)).api_serial_no == "q"
        client.send_sms.assert_awaited_once()


@pytest.mark.parametrize(
    "receipt_at, serial, accepted, conflict",
    [
        pytest.param("before", "A", True, False, id="receipt-then-match"),
        pytest.param("late", "A", True, False, id="late-binding-then-match"),
        pytest.param("late", "a", True, True, id="late-binding-then-different-case"),
        pytest.param("late", None, True, False, id="late-binding-then-missing"),
        pytest.param("before", None, True, False, id="receipt-then-missing"),
        pytest.param("before", "", True, False, id="receipt-then-empty"),
        pytest.param("before", "a", True, True, id="receipt-then-different-case"),
        pytest.param("before", "B", True, True, id="receipt-then-conflict"),
        pytest.param("before", "B", False, True, id="receipt-then-conflicting-rejection"),
        pytest.param("before", "A", False, True, id="receipt-then-same-serial-rejection"),
        pytest.param("before", None, False, True, id="receipt-then-rejection-without-serial"),
        pytest.param("after", "A", True, False, id="send-then-match"),
        pytest.param("after", None, True, False, id="send-without-serial-then-receipt"),
        pytest.param("after", "B", True, True, id="send-then-conflict"),
    ],
)
async def test_sms_settlement_preserves_first_serial_and_never_resends(
    tmp_path, monkeypatch, receipt_at, serial, accepted, conflict
):
    """控制两笔事务的提交次序，检查首个流水、回执、发送租约和 MQ 结算。"""
    from framework.starter_mq.core.consumer_runner import ConsumerRunner
    from framework.starter_mq.definitions.enums.message_state import MessageState
    from module_system.mq.consumer.sms.sms_send_consumer import SmsSendConsumer

    async with (
        asyncio.timeout(10),
        _sms_delivery_log(tmp_path, monkeypatch) as (delivery, logs, key),
    ):
        received_at = datetime(2026, 12, 15, 10, 30)
        receipt = SmsReceiveResultBO(
            id=key,
            channel_id=1,
            api_serial_no="A",
            success=True,
            receive_time=received_at,
            api_receive_code="DELIVERED",
        )

        async def send_sms(*args, on_request_started):
            await on_request_started()
            if receipt_at == "late":
                await logs.update_sms_receive_result(
                    receipt.model_copy(update={"api_serial_no": None})
                )
            if receipt_at != "after":
                await logs.update_sms_receive_result(receipt)
            return SmsSendRespDTO(
                success=accepted, serial_no=serial, api_code="OK" if accepted else "LIMIT"
            )

        client = SimpleNamespace(send_sms=AsyncMock(side_effect=send_sms))
        consumer, message = _sms_consumer(delivery, client, key, monkeypatch)
        sender = consumer.sms_send_service
        runtime, records, dead_letters, retries, make_delivery = _make_mq_settlement_runtime(
            consumer
        )
        await ConsumerRunner(runtime).run(
            SmsSendConsumer, make_delivery(SmsSendConsumer.__mq_consumer__, message)
        )
        if receipt_at == "after":
            if conflict:
                with pytest.raises(ServiceException) as caught:
                    await logs.update_sms_receive_result(receipt)
                assert caught.value.error_code == GlobalErrorCodeConstants.CONFLICT
            else:
                await logs.update_sms_receive_result(receipt)

        row = await logs.get_sms_log(key)
        if conflict and receipt_at == "after":
            assert row.api_serial_no == serial
            assert row.receive_status == SmsReceiveStatusEnum.INIT.code
            assert row.receive_time is row.api_receive_code is row.api_receive_msg is None
        else:
            assert row.api_serial_no == receipt.api_serial_no
            assert row.receive_status == SmsReceiveStatusEnum.SUCCESS.code
            assert row.receive_time == received_at
            assert row.api_receive_code == "DELIVERED"
            assert row.api_receive_msg == SMS_RECEIVE_DELIVERED_MSG

        assert len(records) == 1
        assert not retries
        assert row.send_claim_until is None
        if conflict and receipt_at != "after":
            assert records[0].state == MessageState.UNKNOWN
            assert len(dead_letters) == 1
            assert row.send_status == SmsSendStatusEnum.SENDING.code
            assert row.send_claim_token is not None
            assert row.send_time is row.api_send_code is row.api_send_msg is None
            with pytest.raises(MessageResultUnknown):
                await sender.do_send_sms(message)
        else:
            assert records[0].state == MessageState.SUCCEEDED
            assert not dead_letters
            assert row.send_status == SmsSendStatusEnum.SUCCESS.code
            assert row.send_claim_token is None
            assert row.send_time is not None
            assert row.api_send_code == "OK"
            await sender.do_send_sms(message)
        client.send_sms.assert_awaited_once()


@pytest.mark.parametrize("status_code", [502, 504, 500, 503, 408])
async def test_sms_gateway_errors_settle_as_unknown_without_mq_retry(status_code):
    """短信外发收到 502、504 等网关或超时 HTTP 状态时，必须落 SENDING/未知且 MQ 重试 0 次。"""
    import httpx

    from framework.starter_mq.core.consumer_runner import ConsumerRunner
    from framework.starter_mq.definitions.enums.message_state import MessageState
    from module_system.framework.sms.client.abstract_sms_client import AbstractSmsClient
    from module_system.mq.consumer.sms.sms_send_consumer import SmsSendConsumer

    delivery = NotificationDeliveryServiceImpl()
    attempt = DeliveryAttempt(claim_token="claim-gateway")
    delivery._claim = AsyncMock(return_value=attempt)
    delivery._started = AsyncMock()
    delivery._finish = AsyncMock()

    async def send(started):
        await started()
        AbstractSmsClient.raise_for_definite_http_failure(
            httpx.Response(
                status_code,
                request=httpx.Request("POST", "https://sms-gateway.invalid/send"),
                text="gateway upstream raw body",
            )
        )

    class _Consumer:
        __mq_consumer__ = SmsSendConsumer.__mq_consumer__

        async def handle(self, message, _context):
            await delivery.execute("sms", message.log_id, send=send, result_values=lambda _r: {})

    runtime, recorded, dead_letters, retries, make_delivery = _make_mq_settlement_runtime(
        _Consumer()
    )
    msg = SmsSendMessage(
        message_id="b" * 32,
        log_id=77,
        mobile="13800138000",
        channel_id=1,
        api_template_id="tpl-1",
    )
    await ConsumerRunner(runtime).run(_Consumer, make_delivery(_Consumer.__mq_consumer__, msg))

    assert delivery._started.await_count == 1
    assert delivery._finish.await_args.kwargs["send_status"] == SmsSendStatusEnum.SENDING.code
    assert recorded[0].state == MessageState.UNKNOWN
    assert len(retries) == 0
    assert len(dead_letters) == 1


@pytest.mark.parametrize(
    "status_code, receipt_at",
    [(code, None) for code in (400, 401, 403, 429)]
    + [(429, stage) for stage in ("before_finish", "before_claim", "before_start")],
)
async def test_sms_definite_http_rejections_retry_only_without_a_receipt(
    tmp_path, monkeypatch, status_code, receipt_at
):
    """重放实际入队的消息体，明确拒绝与终态回执交错时不得再次请求厂商。"""
    import json
    import time

    import httpx

    from framework.starter_mq.core.consumer_runner import ConsumerRunner
    from framework.starter_mq.definitions.enums.message_state import MessageState
    from module_system.mq.consumer.sms.sms_send_consumer import SmsSendConsumer

    async with (
        asyncio.timeout(15),
        _sms_delivery_log(tmp_path, monkeypatch) as (delivery, logs, key),
    ):
        receipt = SmsReceiveResultBO(
            id=key,
            channel_id=1,
            api_serial_no="A",
            success=True,
            receive_time=datetime(2026, 12, 15, 10, 30),
            api_receive_code="DELIVERED",
        )
        requests = 0

        async def respond(request):
            nonlocal requests
            requests += 1
            if requests == 1:
                if receipt_at == "before_finish":
                    await logs.update_sms_receive_result(receipt)
                return httpx.Response(status_code, request=request)
            return httpx.Response(200, request=request, json={"Code": "OK", "BizId": "A"})

        client = await _sms_provider_client("ALIYUN")
        send = client.send_sms

        async def send_sms(*args, on_request_started):
            if requests == 1 and receipt_at == "before_start":
                await logs.update_sms_receive_result(receipt)
            return await send(*args, on_request_started=on_request_started)

        client.send_sms = AsyncMock(side_effect=send_sms)
        consumer, message = _sms_consumer(delivery, client, key, monkeypatch)
        runtime, records, dead_letters, retries, make_delivery = _make_mq_settlement_runtime(
            consumer
        )
        runner = ConsumerRunner(runtime)
        delivery._finish = AsyncMock(wraps=delivery._finish)
        async with httpx.AsyncClient(transport=httpx.MockTransport(respond)) as http:
            client._http_client = http
            await runner.run(
                SmsSendConsumer, make_delivery(SmsSendConsumer.__mq_consumer__, message)
            )
            first = await logs.get_sms_log(key)
            if receipt_at == "before_claim":
                await logs.update_sms_receive_result(receipt)
            if retries:
                definition, envelope, body = retries[0]
                item = make_delivery(definition, message)
                item.body = body
                item.retry = True
                while (remaining := envelope.ready_at - time.time()) > 0:
                    await asyncio.sleep(remaining)
                await runner.run(SmsSendConsumer, item)

        states = [record.state for record in records]
        row = await logs.get_sms_log(key)
        assert requests == (2 if receipt_at is None else 1), states
        assert delivery._finish.await_count == requests
        assert client.send_sms.await_count == (2 if receipt_at in (None, "before_start") else 1)
        if receipt_at == "before_finish":
            assert not retries
            assert states == [MessageState.UNKNOWN]
            assert row.send_status == SmsSendStatusEnum.SENDING.code
            assert row.send_claim_token is not None
            assert row.send_claim_until is None
            assert row.send_time is row.api_send_msg is None
        else:
            assert len(retries) == 1
            assert first.send_status == SmsSendStatusEnum.FAILURE.code
            assert first.receive_status == SmsReceiveStatusEnum.INIT.code
            assert first.send_claim_token is first.send_claim_until is None
            if receipt_at is None:
                assert states == [MessageState.RETRY, MessageState.SUCCEEDED]
                assert not dead_letters
                assert row.send_status == SmsSendStatusEnum.SUCCESS.code
                return
            assert states == [MessageState.RETRY, MessageState.UNKNOWN]
            assert row.send_status == first.send_status
            assert (row.send_claim_token is not None) == (receipt_at == "before_start")
            assert (row.send_claim_until is not None) == (receipt_at == "before_start")
            assert row.send_time == first.send_time
            assert row.api_send_msg == first.api_send_msg
        assert len(dead_letters) == 1
        assert json.loads(dead_letters[0][1])["error_type"] == "MessageResultUnknown"
        assert row.receive_status == SmsReceiveStatusEnum.SUCCESS.code
        assert row.receive_time == receipt.receive_time
        assert row.api_receive_code == receipt.api_receive_code
        assert row.api_serial_no == receipt.api_serial_no
        client.send_sms.reset_mock()
        with pytest.raises(MessageResultUnknown):
            await consumer.sms_send_service.do_send_sms(message)
        client.send_sms.assert_not_awaited()


async def _sms_provider_client(provider):
    from module_system.framework.sms.client.providers.aliyun_sms_client import AliyunSmsClient
    from module_system.framework.sms.client.providers.debug_ding_talk_sms_client import (
        DebugDingTalkSmsClient,
    )
    from module_system.framework.sms.client.providers.huawei_sms_client import HuaweiSmsClient
    from module_system.framework.sms.client.providers.qiniu_sms_client import QiniuSmsClient
    from module_system.framework.sms.client.providers.tencent_sms_client import TencentSmsClient

    props_by_provider = {
        "ALIYUN": (AliyunSmsClient, "ak"),
        "HUAWEI": (HuaweiSmsClient, "ak sender"),
        "QINIU": (QiniuSmsClient, "ak"),
        "DEBUG_DING_TALK": (DebugDingTalkSmsClient, "ak"),
        "TENCENT": (TencentSmsClient, "ak 1400001"),
    }
    client_cls, api_key = props_by_provider[provider]
    client = client_cls(
        SmsChannelProperties(
            id=1, signature="渡山", code=provider, api_key=api_key, api_secret="sk"
        )
    )
    await client.http_client.aclose()
    return client


@pytest.mark.parametrize("provider", ["ALIYUN", "HUAWEI", "QINIU", "DEBUG_DING_TALK", "TENCENT"])
@pytest.mark.parametrize("status_code", [502, 504])
async def test_all_sms_providers_treat_gateway_502_504_as_unknown_without_retry(
    monkeypatch, provider, status_code
):
    """全部短信厂商客户端收到 502、504 网关错误时，经真实投递与 MQ 结算均落未知且不重试。"""
    import httpx
    from tencentcloud.common.exception.tencent_cloud_sdk_exception import TencentCloudSDKException

    from module_system.framework.sms.client.providers import tencent_sms_client

    client = await _sms_provider_client(provider)
    if provider == "TENCENT":

        class _GatewayErrorSdk:
            def __init__(self, *_args):
                pass

            def SendSms(self, _req):
                raise TencentCloudSDKException("ServerNetworkError", f"HTTP {status_code} gateway")

        monkeypatch.setattr(tencent_sms_client.sms_client, "SmsClient", _GatewayErrorSdk)
    else:
        client._http_client = httpx.AsyncClient(
            transport=httpx.MockTransport(
                lambda request: httpx.Response(
                    status_code, request=request, text=f"HTTP {status_code} gateway"
                )
            )
        )

    await _assert_unknown_sms_delivery(monkeypatch, provider, client)


async def _assert_unknown_sms_delivery(monkeypatch, provider, client):
    from framework.starter_mq.core.consumer_runner import ConsumerRunner
    from framework.starter_mq.definitions.enums.message_state import MessageState
    from module_system.mq.consumer.sms.sms_send_consumer import SmsSendConsumer

    delivery = NotificationDeliveryServiceImpl()
    attempt = DeliveryAttempt(claim_token="claim-provider")
    delivery._claim = AsyncMock(return_value=attempt)
    delivery._started = AsyncMock()
    delivery._finish = AsyncMock()

    causes = []

    async def execute(*args, **kwargs):
        try:
            await delivery.execute(*args, **kwargs)
        except MessageResultUnknown as error:
            causes.append(error.__cause__)
            raise

    sms_service = SmsSendServiceImpl()
    sms_service.environment = ApplicationEnvironmentEnum.DEVELOPMENT
    sms_service.delivery = SimpleNamespace(execute=execute)
    channel_do = SimpleNamespace(id=1, status=StatusEnum.ENABLE.code, code=provider)
    sms_service._validate_sms_channel = AsyncMock(return_value=channel_do)
    sms_service.sms_log_service = SimpleNamespace(
        get_sms_log=AsyncMock(
            return_value=SimpleNamespace(
                template_type=2, template_code="notice", template_params={"title": "t"}
            )
        )
    )
    monkeypatch.setattr(
        SmsChannelProperties, "model_validate", Mock(return_value=client.properties)
    )
    sms_service.sms_client_factory = SimpleNamespace(
        create_or_update_sms_client=Mock(return_value=client)
    )

    consumer = SmsSendConsumer()
    consumer.sms_send_service = sms_service
    runtime, recorded, dead_letters, retries, make_delivery = _make_mq_settlement_runtime(consumer)
    msg = SmsSendMessage(
        message_id="d" * 32,
        log_id=79,
        mobile="13800138000",
        channel_id=1,
        api_template_id="tpl-1",
    )
    try:
        async with asyncio.timeout(5):
            await ConsumerRunner(runtime).run(
                SmsSendConsumer, make_delivery(SmsSendConsumer.__mq_consumer__, msg)
            )
    finally:
        await client.http_client.aclose()

    assert len(causes) == 1 and isinstance(causes[0], DeliveryUncertainFailure)
    assert delivery._started.await_count == 1
    assert delivery._finish.await_args.kwargs["send_status"] == SmsSendStatusEnum.SENDING.code
    assert recorded[0].state == MessageState.UNKNOWN
    assert len(retries) == 0
    assert len(dead_letters) == 1

    entry = SimpleNamespace(send_status=delivery._finish.await_args.kwargs["send_status"])
    session = SimpleNamespace(
        execute=AsyncMock(return_value=SimpleNamespace(scalar_one=lambda: entry))
    )

    @asynccontextmanager
    async def transaction(**kwargs):
        yield session

    replay = NotificationDeliveryServiceImpl()
    replay.database = SimpleNamespace(transaction=transaction)
    async with asyncio.timeout(5):
        with pytest.raises(MessageResultUnknown):
            await replay._claim("sms", msg.log_id)
    session.execute.assert_awaited_once()


@pytest.mark.parametrize(
    "provider, payload",
    [
        ("ALIYUN", {"Code": "   "}),
        ("ALIYUN", {"Code": "isv.NEW_STATUS"}),
        ("ALIYUN", {"Code": "isv.MOBILE_NUMBER_ILLEGAL.extra"}),
        ("ALIYUN", {"Code": False}),
        ("ALIYUN", '{"Code":"unexpected","Code":"OK","BizId":"serial"}'),
        ("HUAWEI", {"code": "000000", "result": []}),
        ("HUAWEI", {"code": "000000", "result": {"status": "000000"}}),
        ("HUAWEI", {"code": "000000", "result": [None]}),
        ("HUAWEI", {"code": "000000", "result": [{"status": None}]}),
        ("HUAWEI", {"code": "000000", "result": [{"status": 0}]}),
        ("HUAWEI", {"code": "000000", "result": [{"status": "NEW_STATUS"}]}),
        ("HUAWEI", {"code": "000000", "result": [{"status": "000000"}, {"status": "E200015"}]}),
        ("HUAWEI", {"code": "E999999"}),
        ("HUAWEI", {"code": "E000510", "result": [{"status": "000000"}]}),
        ("TENCENT", []),
        ("TENCENT", [None]),
        ("TENCENT", ["Ok", "FailedOperation.PhoneNumberInBlacklist"]),
        ("TENCENT", ["FailedOperation.NewStatus"]),
        ("TENCENT", [False]),
        ("DEBUG_DING_TALK", {"errcode": False}),
        ("DEBUG_DING_TALK", {"errcode": 999999}),
        ("DEBUG_DING_TALK", {"errcode": "unrecognized"}),
        ("QINIU", {"error": "new_status"}),
        ("QINIU", {"error": ["bad_param"]}),
        ("QINIU", {"error": False, "message_id": "serial"}),
        ("QINIU", {"error": "bad_param", "message_id": "serial"}),
        ("QINIU", {"message_id": "  "}),
        ("QINIU", {"message_id": True}),
    ],
)
async def test_sms_unrecognized_200_response_settles_as_unknown_without_retry(
    monkeypatch, provider, payload
):
    """单收件人响应必须明确且唯一，未知结果不能进入可重发状态。"""
    import httpx
    from tencentcloud.sms.v20210111 import models

    from module_system.framework.sms.client.providers import tencent_sms_client

    client = await _sms_provider_client(provider)
    if provider == "TENCENT":
        response = models.SendSmsResponse()
        response.RequestId = "request"
        response.SendStatusSet = []
        for code in payload:
            item = models.SendStatus()
            item.Code = code
            response.SendStatusSet.append(item)
        sdk = Mock()
        sdk.SendSms.return_value = response
        monkeypatch.setattr(tencent_sms_client.sms_client, "SmsClient", Mock(return_value=sdk))
    else:
        client._http_client = httpx.AsyncClient(
            transport=httpx.MockTransport(
                lambda request: (
                    httpx.Response(200, text=payload)
                    if isinstance(payload, str)
                    else httpx.Response(200, json=payload)
                )
            )
        )

    await _assert_unknown_sms_delivery(monkeypatch, provider, client)
