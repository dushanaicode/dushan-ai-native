import asyncio
from contextvars import ContextVar
from types import SimpleNamespace
from unittest.mock import AsyncMock

import pytest
from pydantic import SecretStr

from fixtures.config_factory import ConfigFactory
from framework.starter_data_permission.config.data_permission_settings import DataPermissionSettings
from framework.starter_data_permission.core.data_access_provider_adapter import (
    DataAccessProviderAdapter,
)
from framework.starter_data_permission.core.data_permission_service import DataPermissionService
from framework.starter_data_permission.exception.data_permission_exception import (
    DataPermissionException,
)
from framework.starter_database.ddl.ddl_cli import DdlCli
from framework.starter_di.context.application_context import ApplicationContext
from framework.starter_security.config.security_settings import SecuritySettings
from framework.starter_security.context.security_context import SecurityContext
from framework.starter_security.core.security_service import SecurityService
from framework.starter_security.definitions.constants.security_error_codes import SecurityErrorCodes
from framework.starter_security.exception.security_exception import SecurityException
from framework.starter_security.model.workload_message import WorkloadMessage
from module_system.mq.message.mail.mail_send_message import MailSendMessage
from module_system.mq.message.sms.sms_send_message import SmsSendMessage
from module_system.mq.producer.mail.mail_producer import MailProducer
from module_system.mq.producer.sms.sms_producer import SmsProducer
from module_system.service.workload.system_workload_service_impl import SystemWorkloadServiceImpl
from module_system.spi.permission.system_data_exemption_provider import SystemDataExemptionProvider

DdlCli._import_models("module_system")
DdlCli._import_models("module_infra")


@pytest.fixture
async def workload_scope(monkeypatch):
    """组装真实授权与豁免链，替换 DI 执行载体。"""
    application = SimpleNamespace()
    outside = SimpleNamespace(application=application, active=True)
    execution = ContextVar("workload_test_execution", default=outside)
    monkeypatch.setattr(ApplicationContext, "current_execution", execution.get)

    async def run_isolated(callback):
        binding = SimpleNamespace(application=application, active=True)
        token = execution.set(binding)
        try:
            return await callback()
        finally:
            binding.active = False
            execution.reset(token)

    application.tasks = SimpleNamespace(run_isolated=run_isolated)
    context = SecurityContext(application)
    models = ConfigFactory.values()["config"]["models"]
    settings = SecuritySettings.model_validate(
        {**models["security"], "enabled": True, "permission_cache_enabled": False}
    )
    workloads = SystemWorkloadServiceImpl()
    workloads.settings = SimpleNamespace(workload_credential=SecretStr("x" * 32))
    workloads.security_settings = settings
    authenticate = AsyncMock(side_effect=workloads.authenticate)
    permissions = DataPermissionService(
        DataPermissionSettings.model_validate(
            {**models["data_permission"], "enabled": True, "cache_enabled": False}
        ),
        context,
        None,
        None,
    )
    exemptions = SystemDataExemptionProvider()
    exemptions.workloads = workloads
    permissions.exemptions = exemptions
    security = SecurityService(settings, None, None, None, context)
    await security.open(
        workloads=SimpleNamespace(authenticate=authenticate),
        data_access=DataAccessProviderAdapter(permissions),
    )
    monkeypatch.setattr(ApplicationContext, "lookup", lambda _: security)
    yield SimpleNamespace(
        security=security,
        context=context,
        permissions=permissions,
        workloads=workloads,
        authenticate=authenticate,
    )
    await security.close()
    await permissions.close()


@pytest.mark.parametrize("ending", ["success", "failure", "cancel"])
@pytest.mark.parametrize(
    ("capability", "resource"),
    [
        ("infra.log.access.clean", "infra_api_access_log"),
        ("infra.log.error.clean", "infra_api_error_log"),
    ],
)
async def test_first_workload_entry_grants_only_current_capability(
    workload_scope, ending, capability, resource
):
    """首次进入只豁免指定日志的读取和删除，异常与取消都释放上下文。"""
    case = workload_scope
    saved = []

    async def clean():
        identity = case.context.current_workload()
        assert identity.capabilities == frozenset({capability})
        assert "infra.log.write" not in identity.capabilities
        case.permissions.authorize_action(resource, "select")
        case.permissions.authorize_action(resource, "delete")
        with pytest.raises(DataPermissionException):
            case.permissions.authorize_action(resource, "insert")
        assert case.permissions.is_exempt(resource, "select")
        assert case.permissions.is_exempt(resource, "delete")
        assert not case.permissions.is_exempt(resource, "insert")
        other = (
            "infra_api_error_log" if resource == "infra_api_access_log" else "infra_api_access_log"
        )
        assert not case.permissions.is_exempt(other, "delete")
        with pytest.raises(DataPermissionException):
            case.permissions.authorize_action(other, "delete")
        assert not case.permissions.is_exempt("system_users", "select")
        saved.extend(case.permissions._exemptions.get())
        assert len(saved) == 2
        if ending == "failure":
            raise RuntimeError("清理失败")
        if ending == "cancel":
            raise asyncio.CancelledError()
        return 7

    if ending == "success":
        assert await case.security.run_workload("module_infra", clean, capability=capability) == 7
    else:
        with pytest.raises(RuntimeError if ending == "failure" else asyncio.CancelledError):
            await case.security.run_workload("module_infra", clean, capability=capability)
    case.authenticate.assert_awaited_once()
    assert all(not entry.active and not entry.frame.active for entry in saved)
    assert case.permissions._active == 0
    assert case.permissions._exemptions.get() == ()
    assert case.context.current_workload() is None
    with pytest.raises(DataPermissionException):
        case.permissions.current()


async def test_nested_system_scope_restores_parent_permissions(workload_scope):
    """显式业务作用域复用首次授权入口，退出后恢复父能力及豁免。"""
    case = workload_scope

    async def clean():
        parent = case.context.current_workload()
        frame = case.permissions.current()
        async with case.workloads.scope("infra.log.write"):
            assert case.permissions.is_exempt("infra_api_access_log", "insert")
            assert not case.permissions.is_exempt("infra_api_access_log", "delete")
        assert case.context.current_workload() is parent
        assert case.permissions.current() is frame
        assert case.permissions.is_exempt("infra_api_access_log", "delete")
        assert not case.permissions.is_exempt("infra_api_access_log", "insert")

    await case.security.run_workload("module_infra", clean, capability="infra.log.access.clean")
    assert case.authenticate.await_count == 2


@pytest.mark.parametrize("provider_present", [False, True])
async def test_empty_or_missing_exemption_provider_keeps_no_data_access(
    workload_scope, provider_present
):
    """空能力或无豁免提供者不扩大记录范围。"""
    case = workload_scope
    if not provider_present:
        case.permissions.exemptions = None

    async def observe():
        with pytest.raises(DataPermissionException):
            case.permissions.authorize_action("infra_data_source_config", "select")
        assert not case.permissions.is_exempt("infra_api_access_log", "delete")
        assert case.permissions._exemptions.get() == ()

    await case.security.run_workload("module_infra", observe, capability="infra.database.observe")


async def test_exemption_rejection_unwinds_before_business(workload_scope):
    """部分豁免建立后再遭拒绝时释放已建豁免，业务不得运行。"""
    case = workload_scope
    case.permissions.exemptions.authorize = AsyncMock(side_effect=[True, False])
    business = AsyncMock()
    with pytest.raises(DataPermissionException):
        await case.security.run_workload(
            "module_infra", business, capability="infra.log.access.clean"
        )
    business.assert_not_awaited()
    assert case.permissions._exemptions.get() == ()
    assert case.permissions._active == 0
    assert case.context.current_workload() is None


@pytest.mark.parametrize("capability", ["unknown", "system.auth"])
async def test_invalid_source_capability_rejected_before_data_access(workload_scope, capability):
    """未经来源授权的能力不能获得表操作权限和数据豁免。"""
    case = workload_scope
    business = AsyncMock()
    with pytest.raises(SecurityException):
        await case.security.run_workload("module_infra", business, capability=capability)
    business.assert_not_awaited()
    assert case.context.current_workload() is None
    assert case.permissions._active == 0


async def test_workload_message_uses_its_verified_single_capability(workload_scope):
    """消息验证后仍只按信封能力建立资源豁免，不扩展到同来源能力。"""
    case = workload_scope
    capability = "infra.log.access.clean"
    identity = await case.workloads.authenticate(
        "module_infra",
        application_id=case.security.settings.application_id,
        domain=case.security.settings.default_domain,
        capability=capability,
    )
    case.security._messages = SimpleNamespace(
        verify_workload=AsyncMock(
            return_value=WorkloadMessage(identity=identity, capability=capability)
        )
    )

    async def consume(payload):
        assert payload == b"body"
        assert case.context.current_workload().capabilities == frozenset({capability})
        assert case.permissions.is_exempt("infra_api_access_log", "delete")
        assert not case.permissions.is_exempt("infra_api_error_log", "delete")

    await case.security.run_workload_message(
        b"x" * 32, b"body", consume, audience="module_infra", capability=capability
    )
    assert case.permissions._exemptions.get() == ()


@pytest.mark.parametrize(
    (
        "producer_cls",
        "method_name",
        "message_factory",
        "expected_cap",
        "outer_source",
        "outer_cap",
        "allowed",
    ),
    [
        (
            "mail",
            "send_mail_message",
            lambda: dict(
                message_id="a" * 32,
                log_id=1,
                to_mails=["receiver@example.com"],
                account_id=2,
                title="主题",
                content="正文",
            ),
            "system.mail.send",
            "system.auth",
            "system.auth",
            True,
        ),
        (
            "mail",
            "send_mail_message",
            lambda: dict(
                message_id="a" * 32,
                log_id=1,
                to_mails=["receiver@example.com"],
                account_id=2,
                title="主题",
                content="正文",
            ),
            "system.mail.send",
            "module_system",
            "system.announcement.publish",
            True,
        ),
        (
            "mail",
            "send_mail_message",
            lambda: dict(
                message_id="a" * 32,
                log_id=1,
                to_mails=["receiver@example.com"],
                account_id=2,
                title="主题",
                content="正文",
            ),
            "system.mail.send",
            "module_infra",
            "infra.log.access.clean",
            False,
        ),
        (
            "sms",
            "send_sms_message",
            lambda: dict(
                message_id="b" * 32,
                log_id=3,
                mobile="13800000000",
                channel_id=4,
                api_template_id="template",
            ),
            "system.sms.send",
            "system.auth",
            "system.auth",
            True,
        ),
        (
            "sms",
            "send_sms_message",
            lambda: dict(
                message_id="b" * 32,
                log_id=3,
                mobile="13800000000",
                channel_id=4,
                api_template_id="template",
            ),
            "system.sms.send",
            "module_system",
            "system.announcement.publish",
            True,
        ),
        (
            "sms",
            "send_sms_message",
            lambda: dict(
                message_id="b" * 32,
                log_id=3,
                mobile="13800000000",
                channel_id=4,
                api_template_id="template",
            ),
            "system.sms.send",
            "module_infra",
            "infra.log.access.clean",
            False,
        ),
    ],
)
async def test_mail_and_sms_producers_authorize_only_declared_workload_sources(
    workload_scope,
    producer_cls,
    method_name,
    message_factory,
    expected_cap,
    outer_source,
    outer_cap,
    allowed,
):
    """邮件/短信发布者在工作负载内按当前来源和域切单项能力，拒绝未声明来源提权。"""
    case = workload_scope
    observed_caps = []

    async def capture_publish(command):
        current = case.context.current_workload()
        assert current is not None
        assert command.workload_capability in current.capabilities
        observed_caps.append((current.audience, current.capabilities))

    producer_type = MailProducer if producer_cls == "mail" else SmsProducer
    message_type = MailSendMessage if producer_cls == "mail" else SmsSendMessage
    producer = producer_type()
    producer.mq_service = SimpleNamespace(
        publish_after_commit=AsyncMock(side_effect=capture_publish)
    )
    producer.security = case.security
    message = message_type.model_validate(message_factory())

    async def invoke():
        parent = case.context.current_workload()
        assert parent.capabilities == frozenset({outer_cap})
        await getattr(producer_type, method_name).__wrapped__(producer, message)
        assert case.context.current_workload() is parent

    if allowed:
        await case.security.run_workload(outer_source, invoke, capability=outer_cap)
        assert observed_caps == [(outer_source, frozenset({expected_cap}))]
    else:
        with pytest.raises(SecurityException) as caught:
            await case.security.run_workload(outer_source, invoke, capability=outer_cap)
        assert caught.value.error_code is SecurityErrorCodes.DENIED
        assert not observed_caps


async def test_two_domain_workload_mq_issue_consume_retry_and_cross_domain_replay_rejected(
    workload_scope,
):
    """使用真实消息安全提供者与消费结算链路验证两域签发消费、重试、错域重放和缺域拒收。"""
    import base64
    from datetime import datetime, timedelta, timezone

    from joserfc import jwt
    from joserfc.jwk import OctKey
    from pydantic import BaseModel

    from framework.starter_mq.config.mq_settings import MQSettings
    from framework.starter_mq.core.consumer_runner import ConsumerRunner
    from framework.starter_mq.core.message_codec import MessageCodec
    from framework.starter_mq.core.mq_service import MQService
    from framework.starter_mq.definitions.constants.mq_error_codes import MQErrorCodes
    from framework.starter_mq.definitions.enums.exhausted_policy import ExhaustedPolicy
    from framework.starter_mq.definitions.enums.message_mode import MessageMode
    from framework.starter_mq.definitions.enums.message_state import MessageState
    from framework.starter_mq.exception.mq_exception import MQException
    from framework.starter_mq.model.consumer_definition import ConsumerDefinition
    from framework.starter_mq.model.publish_command import PublishCommand
    from framework.starter_mq.model.retry_policy import RetryPolicy
    from framework.starter_security.integration.security_execution_provider_adapter import (
        SecurityExecutionProviderAdapter,
    )
    from framework.starter_security.model.workload_identity import WorkloadIdentity
    from module_member.spi.workload.member_workload_capability_provider import (
        MemberWorkloadCapabilityProvider,
    )
    from module_system.spi.auth.system_message_security_provider import (
        SystemMessageSecurityProvider,
    )
    from module_system.spi.workload.system_workload_capability_provider import (
        SystemWorkloadCapabilityProvider,
    )

    class SmsEvent(BaseModel):
        value: int
        retry_once: bool = False

    case = workload_scope
    case.workloads._load_providers(
        (SystemWorkloadCapabilityProvider(), MemberWorkloadCapabilityProvider())
    )
    signing_secret = "test-only-two-domain-mq-jwt-secret-0123456789"
    provider = SystemMessageSecurityProvider()
    provider.settings = SimpleNamespace(
        message_signing_key=SecretStr(signing_secret),
        message_lifetime_seconds=300,
    )
    provider.tokens = SimpleNamespace(resolve_session=AsyncMock(return_value=None))
    provider.workloads = case.workloads

    verify_calls = []
    original_verify_workload = provider.verify_workload

    async def tracked_verify_workload(proof, payload, *, application_id, domain, audience):
        verify_calls.append((domain, audience))
        return await original_verify_workload(
            proof, payload, application_id=application_id, domain=domain, audience=audience
        )

    provider.verify_workload = tracked_verify_workload
    case.security._messages = provider
    adapter = SecurityExecutionProviderAdapter(case.security)

    mq_cfg = MQSettings.model_validate(
        {
            **ConfigFactory.values()["config"]["models"]["mq"],
            "enabled": True,
            "signing_secret": "test-only-envelope-signing-secret-0123456789",
            "renew_seconds": 0.5,
            "lease_seconds": 5.0,
            "command_timeout_seconds": 1.0,
            "handler_timeout_seconds": 5.0,
        }
    )
    codec = MessageCodec(mq_cfg)
    mq_service = MQService()
    mq_service.runtime = SimpleNamespace(
        phase="ready",
        settings=mq_cfg,
        security=adapter,
        monitor=SimpleNamespace(inject=lambda: {}),
        codec=codec,
    )

    class _Span:
        def __enter__(self):
            return self

        def __exit__(self, exc_type, exc, tb):
            return False

        def set_status(self, status):
            pass

    class _MemoryReplay:
        def __init__(self):
            self.records = {}

        def key(self, definition, envelope, *, instance):
            return f"replay:{definition.key}:{envelope.message_id}"

        def lock(self, key):
            return SimpleNamespace(
                is_valid=True,
                release_required=True,
                acquire=AsyncMock(return_value=True),
                renew=AsyncMock(return_value=True),
                release=AsyncMock(),
            )

        async def read(self, key):
            return self.records.get(key)

        async def write(self, key, lock, values):
            self.records[key] = dict(values)

    admin_def = ConsumerDefinition(
        key="sms.admin",
        destination="events.admin",
        mode=MessageMode.STREAM,
        message=SmsEvent,
        group="workers",
        retry=RetryPolicy(count=2, delay_seconds=0.01, backoff=1.0, max_delay_seconds=1.0),
        exhausted=ExhaustedPolicy.DEAD_LETTER,
        session_policy=None,
        workload_capabilities=frozenset({"system.sms.send"}),
        workload_domain=None,
    )
    member_def = ConsumerDefinition(
        key="sms.member",
        destination="events.member",
        mode=MessageMode.STREAM,
        message=SmsEvent,
        group="workers",
        retry=RetryPolicy(count=2, delay_seconds=0.01, backoff=1.0, max_delay_seconds=1.0),
        exhausted=ExhaustedPolicy.DEAD_LETTER,
        session_policy=None,
        workload_capabilities=frozenset({"system.sms.send"}),
        workload_domain="member",
    )

    observed = []

    class AdminHandler:
        __mq_consumer__ = admin_def

        async def handle(self, message, context):
            current = case.context.current_workload()
            observed.append(
                ("admin", current.domain, current.capabilities, message.value, context.attempt)
            )

    class MemberHandler:
        __mq_consumer__ = member_def

        async def handle(self, message, context):
            current = case.context.current_workload()
            observed.append(
                ("member", current.domain, current.capabilities, message.value, context.attempt)
            )
            if message.retry_once and context.attempt == 0:
                raise MQException(MQErrorCodes.CAPACITY)

    instances = {AdminHandler: AdminHandler(), MemberHandler: MemberHandler()}
    records = []
    dead_letters = []
    retries = []
    replay = _MemoryReplay()

    async def save_retry(definition, envelope, body):
        retries.append((definition, envelope, body))

    async def save_dlq(definition, body):
        dead_letters.append((definition, body))

    runtime = SimpleNamespace(
        settings=mq_cfg,
        codec=codec,
        replay=replay,
        instance="inst-1",
        security=adapter,
        application=SimpleNamespace(
            container=SimpleNamespace(get=lambda key: instances[key]),
            tasks=case.security.context.application.tasks,
        ),
        monitor=SimpleNamespace(span=lambda *args, **kwargs: _Span(), extract=lambda headers: None),
        backend=SimpleNamespace(
            dead_letter=AsyncMock(side_effect=save_dlq),
            retry=AsyncMock(side_effect=save_retry),
        ),
        interceptors=(),
        records=SimpleNamespace(append=AsyncMock(side_effect=records.append)),
        call=lambda awaitable: awaitable,
        cancelling=0,
        completed=0,
        duplicates=0,
        rejected=0,
        observation_failures=0,
    )
    runner = ConsumerRunner(runtime)

    def make_delivery(body, *, retry=False):
        return SimpleNamespace(
            body=body,
            retry=retry,
            acknowledge=AsyncMock(),
            release=AsyncMock(),
        )

    # 1. admin 域签发并由默认域消费者消费。
    async with case.security.authorized_workload(
        "system.auth", capability="system.sms.send", domain="admin"
    ):
        admin_msg = await mq_service.prepare(
            PublishCommand(
                "events.admin",
                MessageMode.STREAM,
                SmsEvent(value=1),
                workload_capability="system.sms.send",
            )
        )
    assert (
        await runner.run(AdminHandler, make_delivery(codec.encode(admin_msg.envelope))) == "settled"
    )
    assert records[-1].state is MessageState.SUCCEEDED

    # 2. member 域签发并由非默认域消费者首投重试再消费，全程保留 member 域。
    async with case.security.authorized_workload(
        "member.auth", capability="system.sms.send", domain="member"
    ):
        member_msg = await mq_service.prepare(
            PublishCommand(
                "events.member",
                MessageMode.STREAM,
                SmsEvent(value=2, retry_once=True),
                workload_capability="system.sms.send",
            )
        )
    assert (
        await runner.run(MemberHandler, make_delivery(codec.encode(member_msg.envelope)))
        == "settled"
    )
    assert records[-1].state is MessageState.RETRY
    assert len(retries) == 1
    retry_body = retries[0][2]
    await asyncio.sleep(0.02)
    assert await runner.run(MemberHandler, make_delivery(retry_body, retry=True)) == "settled"
    assert records[-1].state is MessageState.SUCCEEDED
    assert observed == [
        ("admin", "admin", frozenset({"system.sms.send"}), 1, 0),
        ("member", "member", frozenset({"system.sms.send"}), 2, 0),
        ("member", "member", frozenset({"system.sms.send"}), 2, 1),
    ]

    # 3. 错域重放：admin 签发投往 member 消费者、member 签发投往 admin 消费者均一次拒绝且不回退试域。
    verify_calls.clear()
    async with case.security.authorized_workload(
        "system.auth", capability="system.sms.send", domain="admin"
    ):
        admin_for_member = await mq_service.prepare(
            PublishCommand(
                "events.member",
                MessageMode.STREAM,
                SmsEvent(value=3),
                workload_capability="system.sms.send",
            )
        )
    assert (
        await runner.run(MemberHandler, make_delivery(codec.encode(admin_for_member.envelope)))
        == "settled"
    )
    assert records[-1].state is MessageState.REJECTED
    assert verify_calls == [("member", "events.member")]

    verify_calls.clear()
    async with case.security.authorized_workload(
        "member.auth", capability="system.sms.send", domain="member"
    ):
        member_for_admin = await mq_service.prepare(
            PublishCommand(
                "events.admin",
                MessageMode.STREAM,
                SmsEvent(value=4),
                workload_capability="system.sms.send",
            )
        )
    assert (
        await runner.run(AdminHandler, make_delivery(codec.encode(member_for_admin.envelope)))
        == "settled"
    )
    assert records[-1].state is MessageState.REJECTED
    assert verify_calls == [("admin", "events.admin")]
    assert len(observed) == 3

    # 4. 缺域、缺工作负载声明或载荷声明类型错误的令牌均须直接 REJECTED（而非 UNAVAILABLE/RETRY）。
    now_ts = int(datetime.now(timezone.utc).timestamp())
    payload_bytes = SmsEvent(value=5).model_dump_json().encode()
    import hashlib

    payload_digest = hashlib.sha256(payload_bytes).hexdigest()
    oct_key = OctKey.import_key(signing_secret.encode())
    malformed_claims = [
        {
            "iss": case.security.settings.application_id,
            "aud": "events.member",
            "iat": now_ts,
            "exp": now_ts + 60,
            "jti": "missing-domain",
            "payload": payload_digest,
            "kind": "workload",
            "source": "member.auth",
            "capability": "system.sms.send",
        },
        {
            "iss": case.security.settings.application_id,
            "domain": "member",
            "aud": "events.member",
            "iat": now_ts,
            "exp": now_ts + 60,
            "jti": "missing-source",
            "payload": payload_digest,
            "kind": "workload",
            "capability": "system.sms.send",
        },
        {
            "iss": case.security.settings.application_id,
            "domain": "member",
            "aud": "events.member",
            "iat": now_ts,
            "exp": now_ts + 60,
            "jti": "missing-capability",
            "payload": payload_digest,
            "kind": "workload",
            "source": "member.auth",
        },
        {
            "iss": case.security.settings.application_id,
            "domain": "member",
            "aud": "events.member",
            "iat": now_ts,
            "exp": now_ts + 60,
            "jti": "bad-payload-type",
            "payload": 12345,
            "kind": "workload",
            "source": "member.auth",
            "capability": "system.sms.send",
        },
    ]
    for index, claims in enumerate(malformed_claims, 1):
        bad_jwt = jwt.encode({"alg": "HS256"}, claims, oct_key).encode("ascii")
        forged_envelope = codec.sign(
            member_msg.envelope.model_copy(
                update={
                    "message_id": f"{index:032x}",
                    "payload": base64.b64encode(payload_bytes).decode(),
                    "proof": base64.b64encode(bad_jwt).decode(),
                }
            )
        )
        assert (
            await runner.run(MemberHandler, make_delivery(codec.encode(forged_envelope)))
            == "settled"
        )
        assert records[-1].state is MessageState.REJECTED
    assert len(retries) == 1
    assert len(observed) == 3

    # 5. 会话令牌缺少 digest/family 直接报 INVALID，已过期身份签发直接报 EXPIRED。
    bad_session_jwt = jwt.encode(
        {"alg": "HS256"},
        {
            "iss": case.security.settings.application_id,
            "domain": "admin",
            "aud": "events.admin",
            "iat": now_ts,
            "exp": now_ts + 60,
            "jti": "missing-session-claims",
            "payload": payload_digest,
            "kind": "session",
        },
        oct_key,
    ).encode("ascii")
    with pytest.raises(SecurityException) as bad_session_err:
        await provider.verify(
            bad_session_jwt,
            payload_bytes,
            application_id=case.security.settings.application_id,
            domain="admin",
            audience="events.admin",
        )
    assert bad_session_err.value.error_code is SecurityErrorCodes.INVALID

    expired_identity = WorkloadIdentity(
        application_id=case.security.settings.application_id,
        domain="member",
        service_id="svc",
        audience="member.auth",
        capabilities=frozenset({"system.sms.send"}),
        expires_at=datetime.now(timezone.utc) - timedelta(seconds=5),
    )
    with pytest.raises(SecurityException) as expired_err:
        await provider.issue_workload(
            expired_identity,
            payload_bytes,
            audience="events.member",
            capability="system.sms.send",
        )
    assert expired_err.value.error_code is SecurityErrorCodes.EXPIRED
