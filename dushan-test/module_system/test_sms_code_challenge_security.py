from __future__ import annotations

import asyncio
import os
from contextlib import asynccontextmanager
from datetime import datetime, timedelta, timezone
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import AsyncMock
from uuid import uuid4

import pytest
import yaml
from loguru import logger
from pydantic import SecretStr, ValidationError
from sqlalchemy import create_engine, select
from sqlalchemy.ext.asyncio import async_sessionmaker, create_async_engine
from sqlalchemy.sql.elements import False_, Null, True_

from fixtures.config_factory import ConfigFactory
from fixtures.database_fixtures import (
    bind_application_database,
    owned_mysql_checkout,
    owned_mysql_engine,
)
from fixtures.resource_ownership import owned_mysql_database
from framework.common.dates import DateTimeOptions, DateUtils
from framework.common.enums import ApplicationEnvironmentEnum, UserTypeEnum
from framework.common.exception import (
    GlobalErrorCodeConstants,
    IllegalArgumentException,
    ServerException,
    ServiceException,
)
from framework.common.exception.exceptions.remote_service_exception import RemoteServiceException
from framework.common.exception.exceptions.third_party_exception import ThirdPartyException
from framework.starter_database.public import AfterCommitException, DatabaseException
from framework.starter_di.context.application_context import ApplicationContext
from framework.starter_mq.public import MessageResultUnknown, MQErrorCodes, MQException
from framework.starter_security.public import SecurityErrorCodes, SecurityException
from module_system.api.sms.dto.code.sms_code_send_req_dto import SmsCodeSendReqDTO
from module_system.api.sms.dto.code.sms_code_use_req_dto import SmsCodeUseReqDTO
from module_system.api.sms.dto.code.sms_code_validate_req_dto import SmsCodeValidateReqDTO
from module_system.dal.dataobject.sms.sms_code_do import SmsCodeDO
from module_system.dal.mapper.sms.sms_code_mapper import SmsCodeMapper
from module_system.definitions.constants.error_code_constants import ErrorCodeConstants
from module_system.definitions.enums.sms.sms_scene_enum import SmsSceneEnum
from module_system.framework.sms.config.sms_captcha_settings import SmsCaptchaSettings
from module_system.service.sms.sms_code_service import SmsCodeService
from module_system.service.sms.sms_code_service_impl import SmsCodeServiceImpl
from module_system.service.sms.sms_send_service_impl import SmsSendServiceImpl

_SIGNING_KEY = "k" * 48


def _build_service(
    *,
    environment: ApplicationEnvironmentEnum = ApplicationEnvironmentEnum.PRODUCTION,
    signing_key: SecretStr | None = SecretStr(_SIGNING_KEY),
    max_attempts: int = 3,
    expire_times: int = 300,
    send_frequency: int = 60,
    send_maximum_quantity_per_day: int = 10,
    sender_side_effect=None,
) -> tuple[SmsCodeServiceImpl, list[SmsCodeDO], AsyncMock, dict[str, int]]:
    stored: list[SmsCodeDO] = []
    attempts_by_record: dict[str, int] = {}

    async def _insert(row: SmsCodeDO) -> SmsCodeDO:
        row.id = len(stored) + 1
        row.create_time = datetime.now(timezone.utc).replace(tzinfo=None)
        stored.append(row)
        return row

    async def _select_last(mobile: str, scene: int | None) -> SmsCodeDO | None:
        matches = [
            item
            for item in stored
            if item.mobile == mobile and (scene is None or item.scene == scene)
        ]
        return matches[-1] if matches else None

    def _matches(item: SmsCodeDO, conditions) -> bool:
        for cond in conditions:
            col_name = cond.left.key
            val = getattr(item, col_name)
            op_name = cond.operator.__name__
            if isinstance(cond.right, False_):
                right = False
            elif isinstance(cond.right, True_):
                right = True
            elif isinstance(cond.right, Null):
                right = None
            else:
                right = cond.right.value
            if op_name == "eq":
                if val != right:
                    return False
            elif op_name == "is_":
                if val is not right:
                    return False
            elif op_name == "gt":
                if not (val > right):
                    return False
            else:
                raise AssertionError(f"未支持的条件操作符: {op_name}")
        return True

    async def _update_by_condition(values, *conditions) -> int:
        changed = 0
        for item in stored:
            if _matches(item, conditions):
                for key, value in values.items():
                    setattr(item, key, value)
                changed += 1
        return changed

    @asynccontextmanager
    async def _noop_lock(*_args, **_kwargs):
        yield

    @asynccontextmanager
    async def _noop_tx(*_args, **_kwargs):
        yield

    async def _eval_atomic(_key_def, key_args, _script, _argv):
        record_id = key_args[0]
        attempts_by_record[record_id] = attempts_by_record.get(record_id, 0) + 1
        return attempts_by_record[record_id]

    sender = AsyncMock(return_value=1, side_effect=sender_side_effect)
    service = SmsCodeServiceImpl()
    service.mapper = SimpleNamespace(
        insert=AsyncMock(side_effect=_insert),
        select_last_by_mobile=AsyncMock(side_effect=_select_last),
        update_by_condition=AsyncMock(side_effect=_update_by_condition),
    )
    service.sender = SimpleNamespace(send_single_sms=sender)
    service.settings = SmsCaptchaSettings.model_validate(
        {
            **ConfigFactory.values()["config"]["models"]["sms_captcha"],
            "debug_enabled": False,
            "debug_mobiles": [],
            "expire_times": expire_times,
            "max_attempts": max_attempts,
            "send_frequency": send_frequency,
            "send_maximum_quantity_per_day": send_maximum_quantity_per_day,
            "begin_code": 100000,
            "end_code": 999999,
        }
    )
    service.system_settings = SimpleNamespace(message_signing_key=signing_key)
    service.database = SimpleNamespace(transaction=_noop_tx)
    service.locks = SimpleNamespace(with_lock=_noop_lock)
    service.cache = SimpleNamespace(eval_atomic=AsyncMock(side_effect=_eval_atomic))
    service.dates = DateUtils(ConfigFactory.build(DateTimeOptions, "datetime"))
    service.environment = environment
    return service, stored, sender, attempts_by_record


@pytest.mark.unit
def test_sms_code_schema_removes_plaintext_code_and_stores_digest_binding_columns():
    """验证码表模型不得保留明文验证码列，必须包含摘要、盐值、主体绑定、有效期和作废标记。"""
    columns = set(SmsCodeDO.__table__.columns.keys())
    assert "code" not in columns
    for required in (
        "code_digest",
        "code_salt",
        "user_type",
        "user_id",
        "credential_revision",
        "expires_time",
        "is_debug",
        "invalidated",
        "used",
    ):
        assert required in columns


@pytest.mark.unit
@pytest.mark.parametrize(
    "kwargs",
    [
        {"user_id": 10},
        {"credential_revision": 0},
        {"user_id": True, "credential_revision": 1},
        {"user_id": 10, "credential_revision": False},
        {"user_id": 0, "credential_revision": 0},
        {"user_id": -1, "credential_revision": 0},
        {"user_id": 10, "credential_revision": -1},
    ],
)
def test_sms_code_dtos_reject_invalid_or_unpaired_subject_binding(kwargs):
    """主体编号与凭据版本必须成对提供且严格满足整数范围，拒绝布尔值与残缺绑定。"""
    for factory in (
        lambda: SmsCodeSendReqDTO(
            mobile="13800138000",
            scene=SmsSceneEnum.ADMIN_MEMBER_RESET_PASSWORD.code,
            create_ip="127.0.0.1",
            **kwargs,
        ),
        lambda: SmsCodeUseReqDTO(
            mobile="13800138000",
            scene=SmsSceneEnum.ADMIN_MEMBER_RESET_PASSWORD.code,
            code="123456",
            used_ip="127.0.0.1",
            **kwargs,
        ),
        lambda: SmsCodeValidateReqDTO(
            mobile="13800138000",
            scene=SmsSceneEnum.ADMIN_MEMBER_RESET_PASSWORD.code,
            code="123456",
            **kwargs,
        ),
    ):
        with pytest.raises(ValidationError) as exc_info:
            factory()
        assert all(err["type"] == "value_error" for err in exc_info.value.errors())


@pytest.mark.unit
@pytest.mark.parametrize("bad_key", [None, SecretStr("short-key")])
async def test_sms_code_service_fails_fast_when_signing_key_missing_or_weak(bad_key):
    """未配置或弱签发密钥时发送与校验直接报安全配置错误，不退化为明文比对。"""
    service, stored, sender, _ = _build_service(signing_key=bad_key)
    with pytest.raises(SecurityException) as send_err:
        await service.send_sms_code(
            SmsCodeSendReqDTO(
                mobile="13800138000",
                scene=SmsSceneEnum.ADMIN_MEMBER_RESET_PASSWORD.code,
                create_ip="127.0.0.1",
                user_id=7,
                credential_revision=0,
            )
        )
    assert send_err.value.error_code is SecurityErrorCodes.CONFIGURATION
    assert stored == []
    sender.assert_not_awaited()

    with pytest.raises(SecurityException) as validate_err:
        await service.validate_sms_code(
            SmsCodeValidateReqDTO(
                mobile="13800138000",
                scene=SmsSceneEnum.ADMIN_MEMBER_RESET_PASSWORD.code,
                code="123456",
                user_id=7,
                credential_revision=0,
            )
        )
    assert validate_err.value.error_code is SecurityErrorCodes.CONFIGURATION


@pytest.mark.unit
@pytest.mark.parametrize(
    "scene",
    [
        SmsSceneEnum.ADMIN_MEMBER_RESET_PASSWORD,
        SmsSceneEnum.ADMIN_MEMBER_UPDATE_MOBILE,
        SmsSceneEnum.MEMBER_UPDATE_MOBILE,
        SmsSceneEnum.MEMBER_UPDATE_PASSWORD,
        SmsSceneEnum.MEMBER_RESET_PASSWORD,
    ],
)
async def test_subject_bound_scenes_require_subject_and_credential_revision(scene):
    """改密、找回密码与改绑手机号场景必须提供主体编号与凭据版本。"""
    service, stored, sender, _ = _build_service()
    with pytest.raises(IllegalArgumentException):
        await service.send_sms_code(
            SmsCodeSendReqDTO(mobile="13800138000", scene=scene.code, create_ip="127.0.0.1")
        )
    with pytest.raises(IllegalArgumentException):
        await service.validate_sms_code(
            SmsCodeValidateReqDTO(mobile="13800138000", scene=scene.code, code="123456")
        )
    assert stored == []
    sender.assert_not_awaited()


@pytest.mark.unit
async def test_challenge_digest_binds_subject_revision_scene_expiry_and_single_use(monkeypatch):
    """挑战只存带盐验证摘要，绑定主体/凭据版本/场景/有效期，支持合法版本 0 且仅允许单次消费。"""
    service, stored, sender, _ = _build_service(max_attempts=10)
    monkeypatch.setattr(ApplicationContext, "lookup", lambda _cls: service.database)

    length = await service.send_sms_code(
        SmsCodeSendReqDTO(
            mobile="13800138000",
            scene=SmsSceneEnum.ADMIN_MEMBER_RESET_PASSWORD.code,
            create_ip="127.0.0.1",
            user_id=42,
            credential_revision=0,
        )
    )
    assert length == 6
    sender.assert_awaited_once()
    dispatch = sender.await_args.args[0]
    sent_code = dispatch.template_params["code"]
    assert dispatch.user_id == 42
    assert dispatch.user_type == UserTypeEnum.ADMIN.code

    record = stored[0]
    assert not hasattr(record, "code")
    assert len(record.code_digest) == 64
    assert len(record.code_salt) == 32
    assert sent_code not in repr(record.__dict__)
    assert record.user_id == 42
    assert record.credential_revision == 0
    assert record.invalidated is False
    assert record.used is False

    # 错主体被拒绝
    with pytest.raises(ServiceException) as wrong_user:
        await service.use_sms_code(
            SmsCodeUseReqDTO(
                mobile="13800138000",
                scene=SmsSceneEnum.ADMIN_MEMBER_RESET_PASSWORD.code,
                code=sent_code,
                used_ip="127.0.0.1",
                user_id=99,
                credential_revision=0,
            )
        )
    assert wrong_user.value.error_code is ErrorCodeConstants.SMS_CODE_NOT_CORRECT

    # 凭据版本变化后被拒绝
    with pytest.raises(ServiceException) as stale_rev:
        await service.use_sms_code(
            SmsCodeUseReqDTO(
                mobile="13800138000",
                scene=SmsSceneEnum.ADMIN_MEMBER_RESET_PASSWORD.code,
                code=sent_code,
                used_ip="127.0.0.1",
                user_id=42,
                credential_revision=1,
            )
        )
    assert stale_rev.value.error_code is ErrorCodeConstants.SMS_CODE_NOT_CORRECT

    # 跨场景被拒绝
    with pytest.raises(ServiceException) as wrong_scene:
        await service.use_sms_code(
            SmsCodeUseReqDTO(
                mobile="13800138000",
                scene=SmsSceneEnum.ADMIN_MEMBER_UPDATE_MOBILE.code,
                code=sent_code,
                used_ip="127.0.0.1",
                user_id=42,
                credential_revision=0,
            )
        )
    assert wrong_scene.value.error_code is ErrorCodeConstants.SMS_CODE_NOT_FOUND

    # 篡改持久化有效期破坏摘要校验
    original_expires = record.expires_time
    record.expires_time = original_expires + timedelta(hours=1)
    with pytest.raises(ServiceException) as tampered:
        await service.use_sms_code(
            SmsCodeUseReqDTO(
                mobile="13800138000",
                scene=SmsSceneEnum.ADMIN_MEMBER_RESET_PASSWORD.code,
                code=sent_code,
                used_ip="127.0.0.1",
                user_id=42,
                credential_revision=0,
            )
        )
    assert tampered.value.error_code is ErrorCodeConstants.SMS_CODE_NOT_CORRECT
    record.expires_time = original_expires

    # 正确主体、版本 0、场景与原码校验并单次消费成功
    await service.validate_sms_code(
        SmsCodeValidateReqDTO(
            mobile="13800138000",
            scene=SmsSceneEnum.ADMIN_MEMBER_RESET_PASSWORD.code,
            code=sent_code,
            user_id=42,
            credential_revision=0,
        )
    )
    await service.use_sms_code(
        SmsCodeUseReqDTO(
            mobile="13800138000",
            scene=SmsSceneEnum.ADMIN_MEMBER_RESET_PASSWORD.code,
            code=sent_code,
            used_ip="127.0.0.1",
            user_id=42,
            credential_revision=0,
        )
    )
    assert record.used is True

    # 二次消费被拒绝
    with pytest.raises(ServiceException) as replayed:
        await service.use_sms_code(
            SmsCodeUseReqDTO(
                mobile="13800138000",
                scene=SmsSceneEnum.ADMIN_MEMBER_RESET_PASSWORD.code,
                code=sent_code,
                used_ip="127.0.0.1",
                user_id=42,
                credential_revision=0,
            )
        )
    assert replayed.value.error_code is ErrorCodeConstants.SMS_CODE_USED


@pytest.mark.unit
async def test_deliver_false_and_register_scene_constraints():
    """deliver=False 仅记频次与日限额且立即作废不可消费；注册场景禁止绑定已有主体。"""
    service, stored, sender, _ = _build_service()

    with pytest.raises(IllegalArgumentException):
        await service.send_sms_code(
            SmsCodeSendReqDTO(
                mobile="13800138000",
                scene=SmsSceneEnum.ADMIN_MEMBER_RESET_PASSWORD.code,
                create_ip="127.0.0.1",
                user_id=1,
                credential_revision=0,
            ),
            deliver=False,
        )

    length = await service.send_sms_code(
        SmsCodeSendReqDTO(
            mobile="13800138000",
            scene=SmsSceneEnum.ADMIN_MEMBER_RESET_PASSWORD.code,
            create_ip="127.0.0.1",
        ),
        deliver=False,
    )
    assert length == 6
    sender.assert_not_awaited()
    assert len(stored) == 1
    assert stored[0].invalidated is True
    assert stored[0].user_id is None
    assert stored[0].credential_revision is None

    with pytest.raises(ServiceException) as too_fast:
        await service.send_sms_code(
            SmsCodeSendReqDTO(
                mobile="13800138000",
                scene=SmsSceneEnum.ADMIN_MEMBER_RESET_PASSWORD.code,
                create_ip="127.0.0.1",
            ),
            deliver=False,
        )
    assert too_fast.value.error_code is ErrorCodeConstants.SMS_CODE_SEND_TOO_FAST

    with pytest.raises(IllegalArgumentException):
        await service.send_sms_code(
            SmsCodeSendReqDTO(
                mobile="13800138001",
                scene=SmsSceneEnum.ADMIN_MEMBER_REGISTER.code,
                create_ip="127.0.0.1",
                user_id=1,
                credential_revision=0,
            )
        )


def _after_commit_with_cause(cause: BaseException) -> AfterCommitException:
    exc = AfterCommitException()
    exc.__cause__ = BaseExceptionGroup("数据库提交后动作", [cause])
    return exc


@pytest.mark.unit
@pytest.mark.parametrize(
    "dispatch_error",
    [
        ServiceException(ErrorCodeConstants.SMS_TEMPLATE_DISABLED),
        ServiceException(ErrorCodeConstants.SMS_CHANNEL_DISABLE),
        ServiceException(GlobalErrorCodeConstants.ERROR_CONFIGURATION, msg="调试渠道禁止验证码"),
        IllegalArgumentException(msg="非法发送参数"),
        MQException(MQErrorCodes.CAPACITY),
        _after_commit_with_cause(MQException(MQErrorCodes.CLOSED)),
    ],
)
async def test_definite_dispatch_rejection_invalidates_challenge_and_keeps_quota_and_response(
    dispatch_error, monkeypatch
):
    """确认未受理的外发失败立即作废对应挑战，保留限流日限额与外部同形响应，并单列拒绝日志。"""
    service, stored, _sender, _ = _build_service(sender_side_effect=dispatch_error)
    monkeypatch.setattr(ApplicationContext, "lookup", lambda _cls: service.database)
    captured_logs: list[str] = []
    sink_id = logger.add(captured_logs.append, level="WARNING")
    try:
        length = await service.send_sms_code(
            SmsCodeSendReqDTO(
                mobile="13800138000",
                scene=SmsSceneEnum.ADMIN_MEMBER_RESET_PASSWORD.code,
                create_ip="127.0.0.1",
                user_id=7,
                credential_revision=2,
            )
        )
    finally:
        logger.remove(sink_id)

    assert length == 6
    assert len(stored) == 1
    assert stored[0].invalidated is True
    assert any("delivery_status=rejected" in line for line in captured_logs)

    # 保留频率限制，不能因投递失败绕过冷却
    with pytest.raises(ServiceException) as too_fast:
        await service.send_sms_code(
            SmsCodeSendReqDTO(
                mobile="13800138000",
                scene=SmsSceneEnum.ADMIN_MEMBER_RESET_PASSWORD.code,
                create_ip="127.0.0.1",
                user_id=7,
                credential_revision=2,
            )
        )
    assert too_fast.value.error_code is ErrorCodeConstants.SMS_CODE_SEND_TOO_FAST

    # 已作废挑战不可通过校验或消费
    sent_code = _sender.await_args.args[0].template_params["code"]
    with pytest.raises(ServiceException) as rejected:
        await service.use_sms_code(
            SmsCodeUseReqDTO(
                mobile="13800138000",
                scene=SmsSceneEnum.ADMIN_MEMBER_RESET_PASSWORD.code,
                code=sent_code,
                used_ip="127.0.0.1",
                user_id=7,
                credential_revision=2,
            )
        )
    assert rejected.value.error_code is ErrorCodeConstants.SMS_CODE_NOT_CORRECT


@pytest.mark.unit
@pytest.mark.parametrize(
    "uncertain_error",
    [
        TimeoutError("broker timed out"),
        MessageResultUnknown("publish outcome unknown"),
        MQException(MQErrorCodes.UNKNOWN),
        MQException(MQErrorCodes.CONFIRMATION),
        DatabaseException(),
        ServerException(GlobalErrorCodeConstants.INTERNAL_SERVER_ERROR),
        RemoteServiceException(),
        ThirdPartyException(),
        AfterCommitException(),
        _after_commit_with_cause(TimeoutError("after-commit timeout")),
        _after_commit_with_cause(ServerException(GlobalErrorCodeConstants.INTERNAL_SERVER_ERROR)),
    ],
)
async def test_uncertain_dispatch_failure_preserves_challenge_and_logs_unknown(
    uncertain_error, monkeypatch
):
    """投递结果未知时保持挑战有效，单独记录未知状态日志，用户收到验证码后仍可单次消费。"""
    service, stored, sender, _ = _build_service(sender_side_effect=uncertain_error)
    monkeypatch.setattr(ApplicationContext, "lookup", lambda _cls: service.database)
    captured_logs: list[str] = []
    sink_id = logger.add(captured_logs.append, level="WARNING")
    try:
        length = await service.send_sms_code(
            SmsCodeSendReqDTO(
                mobile="13800138000",
                scene=SmsSceneEnum.ADMIN_MEMBER_RESET_PASSWORD.code,
                create_ip="127.0.0.1",
                user_id=7,
                credential_revision=2,
            )
        )
    finally:
        logger.remove(sink_id)

    assert length == 6
    assert len(stored) == 1
    assert stored[0].invalidated is False
    assert any("delivery_status=unknown" in line for line in captured_logs)

    sent_code = sender.await_args.args[0].template_params["code"]
    await service.use_sms_code(
        SmsCodeUseReqDTO(
            mobile="13800138000",
            scene=SmsSceneEnum.ADMIN_MEMBER_RESET_PASSWORD.code,
            code=sent_code,
            used_ip="127.0.0.1",
            user_id=7,
            credential_revision=2,
        )
    )
    assert stored[0].used is True


@pytest.mark.unit
async def test_sqlite_mapper_enforces_conditional_consume_and_supersede_invalidation(monkeypatch):
    """通过真实 SQLAlchemy 映射与 SQLite 数据库验证条件消费、重发旧挑战作废和过期拒绝。"""
    engine = create_async_engine("sqlite+aiosqlite:///:memory:")
    async with engine.begin() as conn:
        await conn.run_sync(SmsCodeDO.__table__.create)
    session_factory = async_sessionmaker(engine, expire_on_commit=False)

    current_session = None

    class _Provider:
        @asynccontextmanager
        async def transaction(self, **_kwargs):
            nonlocal current_session
            previous = current_session
            async with session_factory() as session:
                current_session = session
                try:
                    yield session
                    await session.commit()
                except BaseException:
                    await session.rollback()
                    raise
                finally:
                    current_session = previous

        async def execute(self, stmt, write: bool = False):
            if current_session is not None:
                return await current_session.execute(stmt)
            async with session_factory() as session:
                result = await session.execute(stmt)
                if write:
                    await session.commit()
                return result

    provider = _Provider()

    class _SqliteSmsCodeMapper(SmsCodeMapper):
        async def read(self, stmt):
            return await provider.execute(stmt, write=False)

        async def write(self, stmt):
            return await provider.execute(stmt, write=True)

        async def insert(self, entity: SmsCodeDO):
            now = datetime.now(timezone.utc).replace(tzinfo=None)
            entity.creator = ""
            entity.updater = ""
            entity.create_time = now
            entity.update_time = now
            entity.deleted = False
            assert current_session is not None
            current_session.add(entity)
            await current_session.flush()
            return entity

    @asynccontextmanager
    async def _noop_lock(*_args, **_kwargs):
        yield

    sender = AsyncMock(return_value=1)
    service = SmsCodeServiceImpl()
    service.mapper = _SqliteSmsCodeMapper()
    service.sender = SimpleNamespace(send_single_sms=sender)
    service.settings = SmsCaptchaSettings.model_validate(
        {
            **ConfigFactory.values()["config"]["models"]["sms_captcha"],
            "debug_enabled": False,
            "debug_mobiles": [],
            "expire_times": 300,
            "max_attempts": 5,
            "send_frequency": 1,
            "send_maximum_quantity_per_day": 10,
            "begin_code": 100000,
            "end_code": 999999,
        }
    )
    service.system_settings = SimpleNamespace(message_signing_key=SecretStr(_SIGNING_KEY))
    service.database = provider
    service.locks = SimpleNamespace(with_lock=_noop_lock)
    service.cache = SimpleNamespace(eval_atomic=AsyncMock(return_value=1))
    service.dates = DateUtils(ConfigFactory.build(DateTimeOptions, "datetime"))
    service.environment = ApplicationEnvironmentEnum.PRODUCTION
    monkeypatch.setattr(ApplicationContext, "lookup", lambda _cls: provider)

    try:
        # 签发第一条，随后回退其 create_time 以允许重发，验证旧挑战自动作废
        await service.send_sms_code(
            SmsCodeSendReqDTO(
                mobile="13800138009",
                scene=SmsSceneEnum.MEMBER_RESET_PASSWORD.code,
                create_ip="127.0.0.1",
                user_id=88,
                credential_revision=0,
            )
        )
        first_code = sender.await_args.args[0].template_params["code"]
        async with session_factory() as session:
            first_row = (await session.scalars(select(SmsCodeDO))).one()
            first_id = first_row.id
            first_row.create_time = first_row.create_time - timedelta(seconds=10)
            await session.commit()

        await service.send_sms_code(
            SmsCodeSendReqDTO(
                mobile="13800138009",
                scene=SmsSceneEnum.MEMBER_RESET_PASSWORD.code,
                create_ip="127.0.0.1",
                user_id=88,
                credential_revision=0,
            )
        )
        second_code = sender.await_args.args[0].template_params["code"]

        async with session_factory() as session:
            rows = (await session.scalars(select(SmsCodeDO).order_by(SmsCodeDO.id.asc()))).all()
            assert len(rows) == 2
            assert rows[0].id == first_id and rows[0].invalidated is True
            assert rows[1].invalidated is False

        if first_code != second_code:
            with pytest.raises(ServiceException) as old_rejected:
                await service.use_sms_code(
                    SmsCodeUseReqDTO(
                        mobile="13800138009",
                        scene=SmsSceneEnum.MEMBER_RESET_PASSWORD.code,
                        code=first_code,
                        used_ip="127.0.0.1",
                        user_id=88,
                        credential_revision=0,
                    )
                )
            assert old_rejected.value.error_code is ErrorCodeConstants.SMS_CODE_NOT_CORRECT

        await service.use_sms_code(
            SmsCodeUseReqDTO(
                mobile="13800138009",
                scene=SmsSceneEnum.MEMBER_RESET_PASSWORD.code,
                code=second_code,
                used_ip="127.0.0.1",
                user_id=88,
                credential_revision=0,
            )
        )
        with pytest.raises(ServiceException) as second_replay:
            await service.use_sms_code(
                SmsCodeUseReqDTO(
                    mobile="13800138009",
                    scene=SmsSceneEnum.MEMBER_RESET_PASSWORD.code,
                    code=second_code,
                    used_ip="127.0.0.1",
                    user_id=88,
                    credential_revision=0,
                )
            )
        assert second_replay.value.error_code is ErrorCodeConstants.SMS_CODE_USED
    finally:
        await engine.dispose()


@pytest.mark.unit
async def test_send_sms_code_isolates_dispatch_in_requires_new_transaction(monkeypatch):
    """外层存在事务时，投递短信必须在独立 requires_new 事务中执行，既不污染外层事务也不让提交后拒绝逃逸。"""
    service, stored, _sender, _ = _build_service()
    tx_stack: list[dict[str, object]] = []
    propagations: list[str] = []

    class _NestedTxDatabase:
        @asynccontextmanager
        async def transaction(self, *, propagation: str = "required"):
            propagations.append(propagation)
            if propagation == "required" and tx_stack:
                current = tx_stack[-1]
                try:
                    yield current
                except BaseException:
                    current["rollback_only"] = True
                    raise
                return
            frame: dict[str, object] = {"rollback_only": False, "callbacks": []}
            tx_stack.append(frame)
            primary = None
            try:
                yield frame
            except BaseException as error:
                primary = error
                raise
            finally:
                tx_stack.pop()
                if primary is None:
                    if frame["rollback_only"]:
                        raise DatabaseException()
                    errors = []
                    for callback in frame["callbacks"]:
                        try:
                            await callback()
                        except BaseException as cb_error:
                            errors.append(cb_error)
                    if errors:
                        exc = AfterCommitException()
                        exc.__cause__ = BaseExceptionGroup("数据库提交后动作", errors)
                        raise exc

        def after_commit(self, callback):
            assert tx_stack, "必须在事务内注册提交后回调"
            tx_stack[-1]["callbacks"].append(callback)

    db = _NestedTxDatabase()
    service.database = db
    monkeypatch.setattr(ApplicationContext, "lookup", lambda _cls: db)

    # 场景 1：外层事务内投递遇到模板停用，必须进入独立 requires_new 事务，外层不置 rollback_only 且挑战立即作废
    async def _disabled_send(_dispatch):
        async with db.transaction(propagation="required"):
            raise ServiceException(ErrorCodeConstants.SMS_TEMPLATE_DISABLED)

    service.sender = SimpleNamespace(send_single_sms=AsyncMock(side_effect=_disabled_send))
    async with db.transaction(propagation="required") as outer_frame:
        length = await service.send_sms_code(
            SmsCodeSendReqDTO(
                mobile="13800138011",
                scene=SmsSceneEnum.ADMIN_MEMBER_RESET_PASSWORD.code,
                create_ip="127.0.0.1",
                user_id=501,
                credential_revision=0,
            )
        )
        assert length == 6
        assert outer_frame["rollback_only"] is False
    assert stored[-1].invalidated is True
    assert propagations == ["required", "requires_new", "requires_new", "required", "requires_new"]

    # 场景 2：外层事务内投递在提交后触发 MQ 容量满拒绝，必须在 send_sms_code 返回前当场触发并作废挑战
    propagations.clear()

    async def _after_commit_rejected_send(_dispatch):
        async with db.transaction(propagation="required"):

            async def _reject_publish():
                raise MQException(MQErrorCodes.CAPACITY)

            db.after_commit(_reject_publish)
            return 1

    service.sender = SimpleNamespace(
        send_single_sms=AsyncMock(side_effect=_after_commit_rejected_send)
    )
    async with db.transaction(propagation="required") as outer_frame:
        length = await service.send_sms_code(
            SmsCodeSendReqDTO(
                mobile="13800138012",
                scene=SmsSceneEnum.ADMIN_MEMBER_RESET_PASSWORD.code,
                create_ip="127.0.0.1",
                user_id=502,
                credential_revision=0,
            )
        )
        assert length == 6
        assert outer_frame["rollback_only"] is False
        assert outer_frame["callbacks"] == []
        assert stored[-1].invalidated is True


def _create_prod_sms_code_app(
    folder: Path,
    *,
    db_url: str,
    redis_port: int | None,
    enable_cache: bool,
):
    """构造与真 MySQL/Redis 验证一致的生产环境最小应用实例。"""
    from server.bootstrap.bootstrap_step_spec import APP_BOOTSTRAP_STEPS
    from server.starter_server import StarterServer

    values = ConfigFactory.values()
    values["modules"]["enabled"] = ["framework", "system"]
    values["server"].update(debug=False, reload=False, docs_enabled=False)
    values["log"]["enable_file_overall"] = False
    values["log"]["console_level"] = "WARNING"
    values["banner"]["enabled"] = False
    models = values["config"]["models"]
    models["sms_captcha"].update(
        debug_enabled=False,
        debug_mobiles=[],
        expire_times=300,
        max_attempts=3,
        send_frequency=1,
        send_maximum_quantity_per_day=20,
        begin_code=100000,
        end_code=999999,
    )
    models["database"].update(
        enabled=True,
        health_check_enabled=False,
        id_strategy="snowflake",
        snowflake_machine_id=919,
        sources=[
            dict(
                name="primary",
                url=db_url,
                role="primary",
                weight=100,
                pool=None,
                tls=None,
            )
        ],
    )
    models["security"].update(enabled=True, permission_cache_enabled=False, bizlog_enabled=False)
    models["data_permission"].update(enabled=True, cache_enabled=False)
    if enable_cache:
        models["cache"].update(enabled=True, host="127.0.0.1", port=redis_port)
    else:
        models["cache"].update(enabled=False)
    models["system"].update(
        workload_credential=uuid4().hex + uuid4().hex,
        message_signing_key=uuid4().hex + uuid4().hex,
        sms_callback_token=uuid4().hex + uuid4().hex,
    )
    (folder / "application.yaml").write_text(
        yaml.safe_dump(values, allow_unicode=True), encoding="utf-8"
    )
    (folder / "application-prod.yaml").write_text("{}\n", encoding="utf-8")
    selected_step_names = {
        "配置绑定",
        "Loguru 日志",
        "模块定义与国际化",
        "数据库资源",
        "数据权限",
        "本站安全资源",
    }
    if enable_cache:
        selected_step_names.add("缓存资源")
    selected_steps = tuple(step for step in APP_BOOTSTRAP_STEPS if step.name in selected_step_names)
    return StarterServer.create_app(
        base_dir=folder, app_env="prod", environ={}, steps=selected_steps
    )


@pytest.mark.unit
async def test_prod_sms_code_bootstrap_config_and_workload_scope_boot_cleanly(
    tmp_path, monkeypatch
):
    """离线复验生产环境启动配置、数据权限/安全步骤及 system.auth 工作负载授权可正常启动与读写。"""
    from module_system.service.workload.system_workload_service import SystemWorkloadService

    db_file = (tmp_path / "sms_prod_boot.db").as_posix()
    sync_engine = create_engine(f"sqlite:///{db_file}")
    try:
        SmsCodeDO.__table__.create(sync_engine)
    finally:
        sync_engine.dispose()

    runtime_app = _create_prod_sms_code_app(
        tmp_path,
        db_url=f"sqlite+aiosqlite:///{db_file}",
        redis_port=None,
        enable_cache=False,
    )
    sender = AsyncMock(return_value=1)
    monkeypatch.setattr(SmsSendServiceImpl, "send_single_sms", sender)

    @asynccontextmanager
    async def _noop_lock(*_args, **_kwargs):
        yield

    monkeypatch.setattr(SmsCodeServiceImpl, "locks", SimpleNamespace(with_lock=_noop_lock))
    monkeypatch.setattr(
        SmsCodeServiceImpl, "cache", SimpleNamespace(eval_atomic=AsyncMock(return_value=1))
    )

    async with runtime_app.router.lifespan_context(runtime_app):
        application = runtime_app.state.application_context
        with application.execution(), runtime_app.state.database.scope():
            service = application.container.get(SmsCodeService)
            workloads = application.container.get(SystemWorkloadService)
            async with workloads.scope("system.auth"):
                length = await service.send_sms_code(
                    SmsCodeSendReqDTO(
                        mobile="13910002999",
                        scene=SmsSceneEnum.ADMIN_MEMBER_RESET_PASSWORD.code,
                        create_ip="127.0.0.1",
                        user_id=7001,
                        credential_revision=0,
                    )
                )
                assert length == 6
                code = sender.await_args.args[0].template_params["code"]
                await service.use_sms_code(
                    SmsCodeUseReqDTO(
                        mobile="13910002999",
                        scene=SmsSceneEnum.ADMIN_MEMBER_RESET_PASSWORD.code,
                        code=code,
                        used_ip="127.0.0.1",
                        user_id=7001,
                        credential_revision=0,
                    )
                )


@pytest.fixture(scope="module")
def sms_code_real_db_env(tmp_path_factory):
    """使用归属校验夹具创建独占 MySQL 库并表级初始化 system_sms_code，连接独占 Redis。"""
    root = Path(__file__).resolve().parents[2]
    if "DUSHAN_SYSTEM_RESOURCES" not in os.environ:
        pytest.skip("需要本轮独立 MySQL/Redis 资源清单 DUSHAN_SYSTEM_RESOURCES")
    with owned_mysql_database(
        resource_value=os.environ["DUSHAN_SYSTEM_RESOURCES"],
        default_prefix="sms_code_",
        purpose="sms_code_challenge_security",
        repo_root=root,
        sql_files=(),
        include_redis_db=0,
    ) as handle:
        resources, db_name, connection = handle
        sync_engine = owned_mysql_engine(resources, db_name)
        try:
            SmsCodeDO.__table__.create(sync_engine)
        finally:
            sync_engine.dispose()
        yield resources, db_name, connection, tmp_path_factory.mktemp("sms-code-real")


@pytest.mark.asyncio
async def test_real_mysql_redis_concurrent_consume_attempts_expiry_and_invalidation(
    sms_code_real_db_env, monkeypatch
):
    """真 MySQL 与真 Redis 验证：并发消费仅一次成功、错主体/超限/过期/确定失败作废与单候选拒绝。"""
    from module_system.service.workload.system_workload_service import SystemWorkloadService

    resources, db_name, connection, folder = sms_code_real_db_env
    runtime_app = _create_prod_sms_code_app(
        folder,
        db_url=f"mysql+aiomysql://root@127.0.0.1:{resources['mysql_port']}/{db_name}?charset=utf8mb4",
        redis_port=resources["redis_port"],
        enable_cache=True,
    )
    bind_application_database(runtime_app, owned_mysql_checkout(resources, db_name))
    sender = AsyncMock(return_value=1)
    monkeypatch.setattr(SmsSendServiceImpl, "send_single_sms", sender)

    async with runtime_app.router.lifespan_context(runtime_app):
        application = runtime_app.state.application_context
        with application.execution(), runtime_app.state.database.scope():
            service = application.container.get(SmsCodeService)
            workloads = application.container.get(SystemWorkloadService)
            async with workloads.scope("system.auth"):
                # 1. 真 MySQL 落库无明文，错主体/旧版本拒绝，5 路并发消费仅 1 路成功
                mobile_concurrent = "13910002001"
                await service.send_sms_code(
                    SmsCodeSendReqDTO(
                        mobile=mobile_concurrent,
                        scene=SmsSceneEnum.ADMIN_MEMBER_RESET_PASSWORD.code,
                        create_ip="127.0.0.1",
                        user_id=1001,
                        credential_revision=0,
                    )
                )
                valid_code = sender.await_args.args[0].template_params["code"]
                with connection.cursor() as cursor:
                    cursor.execute(
                        "SELECT code_digest, code_salt, user_id, credential_revision, used, invalidated "
                        "FROM system_sms_code WHERE mobile=%s",
                        (mobile_concurrent,),
                    )
                    row = cursor.fetchone()
                    assert row is not None
                    assert len(row[0]) == 64 and len(row[1]) == 32
                    assert valid_code not in row[0]
                    assert row[2:] == (1001, 0, 0, 0)

                with pytest.raises(ServiceException) as wrong_subject:
                    await service.use_sms_code(
                        SmsCodeUseReqDTO(
                            mobile=mobile_concurrent,
                            scene=SmsSceneEnum.ADMIN_MEMBER_RESET_PASSWORD.code,
                            code=valid_code,
                            used_ip="127.0.0.1",
                            user_id=1002,
                            credential_revision=0,
                        )
                    )
                assert wrong_subject.value.error_code is ErrorCodeConstants.SMS_CODE_NOT_CORRECT

                with pytest.raises(ServiceException) as wrong_rev:
                    await service.use_sms_code(
                        SmsCodeUseReqDTO(
                            mobile=mobile_concurrent,
                            scene=SmsSceneEnum.ADMIN_MEMBER_RESET_PASSWORD.code,
                            code=valid_code,
                            used_ip="127.0.0.1",
                            user_id=1001,
                            credential_revision=1,
                        )
                    )
                assert wrong_rev.value.error_code is ErrorCodeConstants.SMS_CODE_NOT_CORRECT

                # 另发独立号码测试 5 路并发消费
                mobile_race = "13910002002"
                await service.send_sms_code(
                    SmsCodeSendReqDTO(
                        mobile=mobile_race,
                        scene=SmsSceneEnum.ADMIN_MEMBER_RESET_PASSWORD.code,
                        create_ip="127.0.0.1",
                        user_id=2001,
                        credential_revision=3,
                    )
                )
                race_code = sender.await_args.args[0].template_params["code"]

                async def _attempt_use():
                    with application.execution(), runtime_app.state.database.scope():
                        async with workloads.scope("system.auth"):
                            await service.use_sms_code(
                                SmsCodeUseReqDTO(
                                    mobile=mobile_race,
                                    scene=SmsSceneEnum.ADMIN_MEMBER_RESET_PASSWORD.code,
                                    code=race_code,
                                    used_ip="127.0.0.1",
                                    user_id=2001,
                                    credential_revision=3,
                                )
                            )

                outcomes = await asyncio.gather(
                    *(_attempt_use() for _ in range(5)), return_exceptions=True
                )
                successes = [item for item in outcomes if item is None]
                failures = [item for item in outcomes if isinstance(item, ServiceException)]
                assert len(successes) == 1
                assert len(failures) == 4
                assert all(
                    err.error_code
                    in {
                        ErrorCodeConstants.SMS_CODE_USED,
                        ErrorCodeConstants.SMS_CODE_ATTEMPTS_EXCEEDED,
                    }
                    for err in failures
                )

                # 2. 真 Redis 原子计数超限后拒绝真码
                mobile_limit = "13910002003"
                await service.send_sms_code(
                    SmsCodeSendReqDTO(
                        mobile=mobile_limit,
                        scene=SmsSceneEnum.MEMBER_RESET_PASSWORD.code,
                        create_ip="127.0.0.1",
                        user_id=3001,
                        credential_revision=0,
                    )
                )
                limit_code = sender.await_args.args[0].template_params["code"]
                wrong_code = "000000" if limit_code != "000000" else "999999"
                for _ in range(3):
                    with pytest.raises(ServiceException) as bad:
                        await service.use_sms_code(
                            SmsCodeUseReqDTO(
                                mobile=mobile_limit,
                                scene=SmsSceneEnum.MEMBER_RESET_PASSWORD.code,
                                code=wrong_code,
                                used_ip="127.0.0.1",
                                user_id=3001,
                                credential_revision=0,
                            )
                        )
                    assert bad.value.error_code is ErrorCodeConstants.SMS_CODE_NOT_CORRECT

                with pytest.raises(ServiceException) as exceeded:
                    await service.use_sms_code(
                        SmsCodeUseReqDTO(
                            mobile=mobile_limit,
                            scene=SmsSceneEnum.MEMBER_RESET_PASSWORD.code,
                            code=limit_code,
                            used_ip="127.0.0.1",
                            user_id=3001,
                            credential_revision=0,
                        )
                    )
                assert exceeded.value.error_code is ErrorCodeConstants.SMS_CODE_ATTEMPTS_EXCEEDED

                # 3. 确定未受理作废挑战并保留限流；过期拒绝
                mobile_reject = "13910002004"
                sender.side_effect = ServiceException(ErrorCodeConstants.SMS_TEMPLATE_DISABLED)
                assert (
                    await service.send_sms_code(
                        SmsCodeSendReqDTO(
                            mobile=mobile_reject,
                            scene=SmsSceneEnum.MEMBER_UPDATE_PASSWORD.code,
                            create_ip="127.0.0.1",
                            user_id=4001,
                            credential_revision=0,
                        )
                    )
                    == 6
                )
                rejected_code = sender.await_args.args[0].template_params["code"]
                with connection.cursor() as cursor:
                    cursor.execute(
                        "SELECT invalidated FROM system_sms_code WHERE mobile=%s",
                        (mobile_reject,),
                    )
                    assert cursor.fetchone() == (1,)
                with pytest.raises(ServiceException) as rejected_use:
                    await service.use_sms_code(
                        SmsCodeUseReqDTO(
                            mobile=mobile_reject,
                            scene=SmsSceneEnum.MEMBER_UPDATE_PASSWORD.code,
                            code=rejected_code,
                            used_ip="127.0.0.1",
                            user_id=4001,
                            credential_revision=0,
                        )
                    )
                assert rejected_use.value.error_code is ErrorCodeConstants.SMS_CODE_NOT_CORRECT

                sender.side_effect = None
                mobile_expired = "13910002005"
                await service.send_sms_code(
                    SmsCodeSendReqDTO(
                        mobile=mobile_expired,
                        scene=SmsSceneEnum.ADMIN_MEMBER_LOGIN.code,
                        create_ip="127.0.0.1",
                    )
                )
                expired_code = sender.await_args.args[0].template_params["code"]
                with connection.cursor() as cursor:
                    cursor.execute(
                        "UPDATE system_sms_code SET expires_time='2000-01-01 00:00:00' WHERE mobile=%s",
                        (mobile_expired,),
                    )
                with pytest.raises(ServiceException) as expired_err:
                    await service.use_sms_code(
                        SmsCodeUseReqDTO(
                            mobile=mobile_expired,
                            scene=SmsSceneEnum.ADMIN_MEMBER_LOGIN.code,
                            code=expired_code,
                            used_ip="127.0.0.1",
                        )
                    )
                assert expired_err.value.error_code is ErrorCodeConstants.SMS_CODE_EXPIRED
