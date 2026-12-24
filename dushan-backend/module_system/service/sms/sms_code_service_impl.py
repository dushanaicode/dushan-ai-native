from __future__ import annotations

import hashlib
import hmac
import math
import secrets
from datetime import datetime, timedelta, timezone

from loguru import logger

from framework.common.dates import DateUtils
from framework.common.enums import ApplicationEnvironmentEnum, UserTypeEnum
from framework.common.exception import (
    BaseBusinessException,
    GlobalErrorCodeConstants,
    IllegalArgumentException,
    ServiceException,
)
from framework.starter_cache.public import CacheHandler, DistributedLock
from framework.starter_database.public import (
    AfterCommitException,
    SessionProvider,
    transactional,
)
from framework.starter_di.public import (
    Inject,
    service,
)
from framework.starter_mq.public import MessageResultUnknown, MQErrorCodes, MQException
from framework.starter_security.public import SecurityErrorCodes, SecurityException
from module_system.config.system_settings import SystemSettings
from module_system.dal.cache.system_cache_key_constants import SystemCacheKeyConstants
from module_system.dal.dataobject.sms.sms_code_do import SmsCodeDO
from module_system.dal.mapper.sms.sms_code_mapper import SmsCodeMapper
from module_system.dal.mapper.sms.sms_log_mapper import SmsLogMapper
from module_system.definitions.constants.error_code_constants import ErrorCodeConstants
from module_system.definitions.constants.sms_code_constants import SmsCodeConstants
from module_system.definitions.enums.sms.sms_scene_enum import SmsSceneEnum
from module_system.framework.sms.config.sms_captcha_settings import SmsCaptchaSettings
from module_system.service.sms.bo.sms_dispatch_bo import SmsDispatchBO
from module_system.service.sms.sms_code_service import SmsCodeService
from module_system.service.sms.sms_send_service import SmsSendService


@service(interface=SmsCodeService)
class SmsCodeServiceImpl(SmsCodeService):
    _DIGEST_DOMAIN = "sms-code-v1"
    MEMBER_SCENES = frozenset(
        {
            SmsSceneEnum.MEMBER_LOGIN.code,
            SmsSceneEnum.MEMBER_UPDATE_MOBILE.code,
            SmsSceneEnum.MEMBER_UPDATE_PASSWORD.code,
            SmsSceneEnum.MEMBER_RESET_PASSWORD.code,
            SmsSceneEnum.MEMBER_DELETE_ACCOUNT.code,
        }
    )
    DEBUG_LOGIN_SCENES = frozenset(
        {
            SmsSceneEnum.ADMIN_MEMBER_LOGIN.code,
            SmsSceneEnum.MEMBER_LOGIN.code,
        }
    )
    SUBJECT_BOUND_SCENES = frozenset(
        {
            SmsSceneEnum.ADMIN_MEMBER_RESET_PASSWORD.code,
            SmsSceneEnum.ADMIN_MEMBER_UPDATE_MOBILE.code,
            SmsSceneEnum.MEMBER_UPDATE_MOBILE.code,
            SmsSceneEnum.MEMBER_UPDATE_PASSWORD.code,
            SmsSceneEnum.MEMBER_RESET_PASSWORD.code,
            SmsSceneEnum.MEMBER_DELETE_ACCOUNT.code,
        }
    )
    _DEFINITE_MQ_REJECTION_CODES = frozenset(
        {
            MQErrorCodes.CONFIGURATION.code,
            MQErrorCodes.CLOSED.code,
            MQErrorCodes.CAPACITY.code,
            MQErrorCodes.DECLARATION.code,
            MQErrorCodes.INVALID.code,
            MQErrorCodes.AUTHENTICATION.code,
            MQErrorCodes.CONFLICT.code,
        }
    )

    mapper: SmsCodeMapper = Inject()
    log_mapper: SmsLogMapper = Inject()
    sender: SmsSendService = Inject()
    settings: SmsCaptchaSettings = Inject()
    system_settings: SystemSettings = Inject()
    database: SessionProvider = Inject()
    locks: DistributedLock = Inject()
    cache: CacheHandler = Inject()
    dates: DateUtils = Inject()
    environment: ApplicationEnvironmentEnum = Inject()

    def _debug_allowed(self, mobile: str, scene: int) -> bool:
        return (
            self.environment is ApplicationEnvironmentEnum.DEVELOPMENT
            and self.settings.debug_enabled
            and mobile in self.settings.debug_mobiles
            and scene in self.DEBUG_LOGIN_SCENES
        )

    def _resolve_user_type(self, scene: int) -> int:
        return UserTypeEnum.MEMBER.code if scene in self.MEMBER_SCENES else UserTypeEnum.ADMIN.code

    def _require_signing_key(self) -> bytes:
        key = self.system_settings.message_signing_key
        if key is None or len(key.get_secret_value()) < 32:
            raise SecurityException(SecurityErrorCodes.CONFIGURATION)
        return key.get_secret_value().encode("utf-8")

    @classmethod
    def _validate_subject_binding(
        cls,
        scene: int,
        user_id: int | None,
        credential_revision: int | None,
        *,
        deliver: bool,
    ) -> None:
        if (user_id is None) != (credential_revision is None):
            raise IllegalArgumentException(msg="绑定主体编号与凭据版本必须同时提供或同时为空")
        if user_id is not None and (
            isinstance(user_id, bool) or not isinstance(user_id, int) or user_id <= 0
        ):
            raise IllegalArgumentException(msg="绑定主体编号必须为正整数")
        if credential_revision is not None and (
            isinstance(credential_revision, bool)
            or not isinstance(credential_revision, int)
            or credential_revision < 0
        ):
            raise IllegalArgumentException(msg="绑定凭据版本必须为非负整数")
        if not deliver:
            if user_id is not None:
                raise IllegalArgumentException(msg="未投递的限流占位记录不得绑定主体")
            return
        if scene in cls.SUBJECT_BOUND_SCENES and user_id is None:
            raise IllegalArgumentException(msg="当前验证码场景必须绑定主体编号与凭据版本")
        if scene == SmsSceneEnum.ADMIN_MEMBER_REGISTER.code and user_id is not None:
            raise IllegalArgumentException(msg="注册验证码场景不得绑定已有主体")

    @classmethod
    def _compute_code_digest(
        cls,
        *,
        signing_key: bytes,
        salt: str,
        mobile: str,
        user_type: int,
        scene: int,
        user_id: int | None,
        credential_revision: int | None,
        expires_time: datetime,
        is_debug: bool,
        code: str,
    ) -> str:
        payload = "|".join(
            (
                cls._DIGEST_DOMAIN,
                salt,
                mobile,
                str(user_type),
                str(scene),
                "" if user_id is None else str(user_id),
                "" if credential_revision is None else str(credential_revision),
                expires_time.replace(microsecond=0).isoformat(timespec="seconds"),
                "1" if is_debug else "0",
                code,
            )
        )
        return hmac.new(signing_key, payload.encode("utf-8"), hashlib.sha256).hexdigest()

    @classmethod
    def _flatten_exception_leaves(cls, error: BaseException | None) -> list[BaseException]:
        if error is None:
            return []
        if isinstance(error, BaseExceptionGroup):
            leaves: list[BaseException] = []
            for sub in error.exceptions:
                leaves.extend(cls._flatten_exception_leaves(sub))
            return leaves
        return [error]

    @classmethod
    def _is_definite_not_accepted(cls, error: BaseException) -> bool:
        """区分确认未受理的拒绝错误与结果未知错误，仅前者可安全作废已落库挑战。"""
        if isinstance(error, AfterCommitException):
            leaves = cls._flatten_exception_leaves(error.__cause__)
            return bool(leaves) and all(cls._is_definite_not_accepted(leaf) for leaf in leaves)
        if isinstance(error, MQException):
            return error.error_code.code in cls._DEFINITE_MQ_REJECTION_CODES
        return isinstance(error, (ServiceException, IllegalArgumentException, SecurityException))

    async def _invalidate_challenge(self, record_id: int | None) -> None:
        if record_id is None:
            raise RuntimeError("短信验证码记录缺少主键，无法执行作废")
        async with self.database.transaction(propagation="requires_new"):
            await self.mapper.update_by_condition(
                {"invalidated": True},
                SmsCodeDO.id == record_id,
                SmsCodeDO.used.is_(False),
                SmsCodeDO.invalidated.is_(False),
            )

    def _normal_code(self) -> str:
        reserved = int(SmsCodeConstants.DEBUG_CODE)
        excludes_debug = self.settings.begin_code <= reserved <= self.settings.end_code
        count = self.settings.end_code - self.settings.begin_code + 1 - int(excludes_debug)
        number = self.settings.begin_code + secrets.randbelow(count)
        if excludes_debug and number >= reserved:
            number += 1
        return str(number).zfill(len(str(self.settings.end_code)))

    async def clean_sms_records(self, cutoff: datetime, batch_size: int) -> int:
        """按创建时间清理全部主体和匿名短信，严格保留截止点上的记录。"""
        count = 0
        for mapper in (self.mapper, self.log_mapper):
            count += await mapper.purge_in_batches_by_condition(
                mapper.model.create_time < cutoff, limit=batch_size
            )
        return count

    async def send_sms_code(self, req_dto, *, deliver: bool = True) -> int:
        scene = SmsSceneEnum.get_by_code(req_dto.scene)
        if scene is None:
            raise ServiceException(ErrorCodeConstants.SMS_SCENE_NOT_FOUND, req_dto.scene)
        self._validate_subject_binding(
            req_dto.scene,
            req_dto.user_id,
            req_dto.credential_revision,
            deliver=deliver,
        )
        signing_key = self._require_signing_key()
        user_type = self._resolve_user_type(req_dto.scene)
        identifier = hashlib.sha256(req_dto.mobile.encode()).hexdigest()
        async with self.locks.with_lock(
            f"system:sms-code:{identifier}",
            client_name="default",
            lease_seconds=45,
            wait_seconds=5,
            critical_section_timeout_seconds=30,
        ):
            async with self.database.transaction(propagation="requires_new"):
                last = await self.mapper.select_last_by_mobile(req_dto.mobile, None)
                now = datetime.now(timezone.utc).replace(tzinfo=None)
                same_day = (
                    last is not None
                    and self.dates.to_timezone(last.create_time.replace(tzinfo=timezone.utc)).date()
                    == self.dates.now().date()
                )
                if (
                    last is not None
                    and (now - last.create_time).total_seconds() < self.settings.send_frequency
                ):
                    raise ServiceException(ErrorCodeConstants.SMS_CODE_SEND_TOO_FAST)
                if same_day and last.today_index >= self.settings.send_maximum_quantity_per_day:
                    raise ServiceException(
                        ErrorCodeConstants.SMS_CODE_EXCEED_SEND_MAXIMUM_QUANTITY_PER_DAY
                    )
                debug = deliver and self._debug_allowed(req_dto.mobile, req_dto.scene)
                if deliver:
                    code = SmsCodeConstants.DEBUG_CODE if debug else self._normal_code()
                    response_length = len(code)
                    digest_secret = code
                    await self.mapper.update_by_condition(
                        {"invalidated": True},
                        SmsCodeDO.mobile == req_dto.mobile,
                        SmsCodeDO.scene == req_dto.scene,
                        SmsCodeDO.used.is_(False),
                        SmsCodeDO.invalidated.is_(False),
                    )
                else:
                    code = ""
                    response_length = len(str(self.settings.end_code))
                    digest_secret = secrets.token_hex(16)
                expires_time = now.replace(microsecond=0) + timedelta(
                    seconds=self.settings.expire_times + (1 if now.microsecond else 0)
                )
                salt = secrets.token_hex(16)
                code_digest = self._compute_code_digest(
                    signing_key=signing_key,
                    salt=salt,
                    mobile=req_dto.mobile,
                    user_type=user_type,
                    scene=req_dto.scene,
                    user_id=req_dto.user_id if deliver else None,
                    credential_revision=req_dto.credential_revision if deliver else None,
                    expires_time=expires_time,
                    is_debug=debug,
                    code=digest_secret,
                )
                row = SmsCodeDO(
                    mobile=req_dto.mobile,
                    code_digest=code_digest,
                    code_salt=salt,
                    user_type=user_type,
                    user_id=req_dto.user_id if deliver else None,
                    credential_revision=req_dto.credential_revision if deliver else None,
                    scene=req_dto.scene,
                    expires_time=expires_time,
                    today_index=last.today_index + 1 if same_day else 1,
                    create_ip=req_dto.create_ip,
                    is_debug=debug,
                    invalidated=not deliver,
                    used=False,
                )
                await self.mapper.insert(row)
                record_id = row.id
                dispatch = (
                    SmsDispatchBO(
                        require_delivery=True,
                        mobile=req_dto.mobile,
                        user_id=req_dto.user_id,
                        user_type=user_type,
                        template_code=scene.template_code,
                        template_params={"code": code},
                        masked_params=("code",),
                    )
                    if deliver and not debug
                    else None
                )
            # 先独立提交频率/日限额与挑战摘要，再执行投递。明确未受理时作废挑战，匿名请求保持同形响应。
            if dispatch is not None:
                try:
                    async with self.database.transaction(propagation="requires_new"):
                        await self.sender.send_single_sms(dispatch)
                except (BaseBusinessException, TimeoutError, MessageResultUnknown) as error:
                    error_code = (
                        error.error_code.code if isinstance(error, BaseBusinessException) else None
                    )
                    if self._is_definite_not_accepted(error):
                        await self._invalidate_challenge(record_id)
                        logger.warning(
                            "验证码短信投递被拒绝，已作废挑战 delivery_status=rejected record_id={} error_type={} code={}",
                            record_id,
                            type(error).__name__,
                            error_code,
                        )
                        if scene is SmsSceneEnum.MEMBER_DELETE_ACCOUNT:
                            raise ServiceException(
                                GlobalErrorCodeConstants.SERVICE_UNAVAILABLE
                            ) from None
                    else:
                        logger.error(
                            "验证码短信投递结果未知，保留挑战待核对 delivery_status=unknown record_id={} error_type={} code={}",
                            record_id,
                            type(error).__name__,
                            error_code,
                        )
            return response_length

    async def _validate(
        self,
        mobile: str,
        code: str,
        scene: int,
        *,
        user_id: int | None,
        credential_revision: int | None,
    ) -> SmsCodeDO:
        """只校验该手机号在此场景下的最新一条验证码，每次比对前先原子占用一次校验次数。

        8888 从不作为正常码生成：当前配置不允许调试时直接拒绝，不消耗真实验证码的次数。
        摘要绑定盐值、主体、凭据版本、场景、有效期和调试标记，并按字节常数时间比对。
        """
        if SmsSceneEnum.get_by_code(scene) is None:
            raise ServiceException(ErrorCodeConstants.SMS_SCENE_NOT_FOUND, scene)
        self._validate_subject_binding(scene, user_id, credential_revision, deliver=True)
        signing_key = self._require_signing_key()
        if code == SmsCodeConstants.DEBUG_CODE and not self._debug_allowed(mobile, scene):
            raise ServiceException(ErrorCodeConstants.SMS_CODE_NOT_CORRECT)
        record = await self.mapper.select_last_by_mobile(mobile, scene)
        if record is None:
            raise ServiceException(ErrorCodeConstants.SMS_CODE_NOT_FOUND)
        if record.is_debug and not self._debug_allowed(mobile, scene):
            raise ServiceException(ErrorCodeConstants.SMS_CODE_NOT_CORRECT)
        now = datetime.now(timezone.utc).replace(tzinfo=None)
        if now >= record.expires_time:
            raise ServiceException(ErrorCodeConstants.SMS_CODE_EXPIRED)
        if record.used:
            raise ServiceException(ErrorCodeConstants.SMS_CODE_USED)
        if record.invalidated:
            raise ServiceException(ErrorCodeConstants.SMS_CODE_NOT_CORRECT)
        remaining_seconds = max(1, math.ceil((record.expires_time - now).total_seconds()))
        attempts = await self.cache.eval_atomic(
            SystemCacheKeyConstants.SMS_CODE_ATTEMPTS,
            (str(record.id),),
            SmsCodeConstants.ATTEMPT_SCRIPT,
            (remaining_seconds,),
        )
        if attempts > self.settings.max_attempts:
            raise ServiceException(ErrorCodeConstants.SMS_CODE_ATTEMPTS_EXCEEDED)
        expected_user_type = self._resolve_user_type(scene)
        expected_digest = self._compute_code_digest(
            signing_key=signing_key,
            salt=record.code_salt,
            mobile=mobile,
            user_type=expected_user_type,
            scene=scene,
            user_id=user_id,
            credential_revision=credential_revision,
            expires_time=record.expires_time,
            is_debug=record.is_debug,
            code=code,
        )
        if (
            record.user_type != expected_user_type
            or record.scene != scene
            or record.user_id != user_id
            or record.credential_revision != credential_revision
            or not hmac.compare_digest(record.code_digest, expected_digest)
        ):
            raise ServiceException(ErrorCodeConstants.SMS_CODE_NOT_CORRECT)
        return record

    @transactional
    async def use_sms_code(self, req_dto) -> None:
        record = await self._validate(
            req_dto.mobile,
            req_dto.code,
            req_dto.scene,
            user_id=req_dto.user_id,
            credential_revision=req_dto.credential_revision,
        )
        now = datetime.now(timezone.utc).replace(tzinfo=None)
        expected_user_type = self._resolve_user_type(req_dto.scene)
        changed = await self.mapper.update_by_condition(
            {
                "used": True,
                "used_time": now,
                "used_ip": req_dto.used_ip,
            },
            SmsCodeDO.id == record.id,
            SmsCodeDO.used.is_(False),
            SmsCodeDO.invalidated.is_(False),
            SmsCodeDO.expires_time > now,
            SmsCodeDO.scene == req_dto.scene,
            SmsCodeDO.user_type == expected_user_type,
            SmsCodeDO.user_id.is_(None)
            if req_dto.user_id is None
            else SmsCodeDO.user_id == req_dto.user_id,
            SmsCodeDO.credential_revision.is_(None)
            if req_dto.credential_revision is None
            else SmsCodeDO.credential_revision == req_dto.credential_revision,
        )
        if changed != 1:
            if now >= record.expires_time:
                raise ServiceException(ErrorCodeConstants.SMS_CODE_EXPIRED)
            raise ServiceException(ErrorCodeConstants.SMS_CODE_USED)

    async def validate_sms_code(self, req_dto) -> None:
        await self._validate(
            req_dto.mobile,
            req_dto.code,
            req_dto.scene,
            user_id=req_dto.user_id,
            credential_revision=req_dto.credential_revision,
        )
