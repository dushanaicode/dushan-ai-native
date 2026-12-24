from __future__ import annotations

import hashlib
import hmac
import math
import secrets
from datetime import datetime, timezone
from typing import override

from loguru import logger
from sqlalchemy import select

from framework.common.dates import DateUtils
from framework.common.enums import StatusEnum, UserTypeEnum
from framework.common.exception import (
    BaseBusinessException,
    IllegalArgumentException,
    ServiceException,
)
from framework.starter_cache.public import CacheHandler, DistributedLock
from framework.starter_database.public import (
    AfterCommitException,
    SessionProvider,
)
from framework.starter_di.public import (
    Inject,
    post_construct_hook,
    service,
)
from framework.starter_mq.public import MessageResultUnknown, MQErrorCodes, MQException
from framework.starter_security.public import (
    LoginSession,
    OpaqueToken,
    PasswordEncoder,
    SecurityErrorCodes,
    SecurityException,
    SecuritySettings,
)
from framework.starter_web.public import (
    RequestContext,
)
from module_system.api.logger.dto.login_log_create_req_dto import LoginLogCreateReqDTO
from module_system.api.sms.dto.code.sms_code_send_req_dto import SmsCodeSendReqDTO
from module_system.api.sms.dto.code.sms_code_use_req_dto import SmsCodeUseReqDTO
from module_system.api.social.dto.social_user_bind_req_dto import SocialUserBindReqDTO
from module_system.api.social.dto.social_user_resp_dto import SocialUserRespDTO
from module_system.config.login_lock_settings import LoginLockSettings
from module_system.config.password_reset_settings import PasswordResetSettings
from module_system.config.system_settings import SystemSettings
from module_system.controller.admin.auth.vo.auth.auth_bind_mobile_req_vo import AuthBindMobileReqVO
from module_system.controller.admin.auth.vo.auth.auth_bind_mobile_sms_send_req_vo import (
    AuthBindMobileSmsSendReqVO,
)
from module_system.controller.admin.auth.vo.auth.auth_login_req_vo import AuthLoginReqVO
from module_system.controller.admin.auth.vo.auth.auth_login_resp_vo import AuthLoginRespVO
from module_system.controller.admin.auth.vo.auth.auth_permission_info_resp_vo import (
    AuthPermissionInfoRespVO,
)
from module_system.controller.admin.auth.vo.auth.auth_recovery_send_req_vo import (
    AuthRecoverySendReqVO,
)
from module_system.controller.admin.auth.vo.auth.auth_register_req_vo import AuthRegisterReqVO
from module_system.controller.admin.auth.vo.auth.auth_reset_password_req_vo import (
    AuthResetPasswordReqVO,
)
from module_system.controller.admin.auth.vo.auth.auth_sms_login_req_vo import AuthSmsLoginReqVO
from module_system.controller.admin.auth.vo.auth.auth_sms_send_req_vo import AuthSmsSendReqVO
from module_system.controller.admin.auth.vo.auth.auth_social_login_req_vo import (
    AuthSocialLoginReqVO,
)
from module_system.convert.auth.auth_convert import AuthConvert
from module_system.dal.cache.login_lock_redis_dao import LoginLockRedisDAO
from module_system.dal.cache.system_cache_key_constants import SystemCacheKeyConstants
from module_system.dal.dataobject.user.admin_user_do import AdminUserDO
from module_system.dal.mapper.auth.system_authentication_mapper import SystemAuthenticationMapper
from module_system.definitions.constants.error_code_constants import ErrorCodeConstants
from module_system.definitions.enums.logger.logger_login_result_enum import LoggerLoginResultEnum
from module_system.definitions.enums.logger.login_log_type_enum import LoginLogTypeEnum
from module_system.definitions.enums.permission.role_code_enum import RoleCodeEnum
from module_system.definitions.enums.sms.sms_scene_enum import SmsSceneEnum
from module_system.service.auth.auth_admin_auth_service import AuthAdminAuthService
from module_system.service.auth.bo.email_reset_state_bo import EmailResetStateBO
from module_system.service.captcha.captcha_service import CaptchaService
from module_system.service.logger.login_log_service import LoginLogService
from module_system.service.mail.bo.mail_dispatch_bo import MailDispatchBO
from module_system.service.mail.mail_send_service import MailSendService
from module_system.service.oauth2.oauth2_client_service import OAuth2ClientService
from module_system.service.oauth2.oauth2_token_service import OAuth2TokenService
from module_system.service.permission.authorization_revision_service import (
    AuthorizationRevisionService,
)
from module_system.service.permission.menu_service import MenuService
from module_system.service.permission.permission_service import PermissionService
from module_system.service.permission.role_service import RoleService
from module_system.service.sms.sms_code_service import SmsCodeService
from module_system.service.social.social_user_service import SocialUserService
from module_system.service.user.admin_user_service import AdminUserService
from module_system.service.workload.system_workload_service import SystemWorkloadService


@service(interface=AuthAdminAuthService)
class AuthAdminAuthServiceImpl(AuthAdminAuthService):
    """管理后台认证 Service 实现类"""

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

    sms_code_service: SmsCodeService = Inject()
    workloads: SystemWorkloadService = Inject()
    user_service: AdminUserService = Inject()
    social_user_service: SocialUserService = Inject()
    login_log_service: LoginLogService = Inject()
    captcha_service: CaptchaService = Inject()
    oauth2_token_service: OAuth2TokenService = Inject()
    oauth2_client_service: OAuth2ClientService = Inject()
    permission_service: PermissionService = Inject()
    revisions: AuthorizationRevisionService = Inject()
    role_service: RoleService = Inject()
    menu_service: MenuService = Inject()
    date_utils: DateUtils = Inject()
    settings: SystemSettings = Inject()
    security_settings: SecuritySettings = Inject()
    authentication: SystemAuthenticationMapper = Inject()
    passwords: PasswordEncoder = Inject()
    login_lock_settings: LoginLockSettings = Inject()
    login_locks: LoginLockRedisDAO = Inject()
    reset_settings: PasswordResetSettings = Inject()
    mail_sender: MailSendService = Inject()
    cache: CacheHandler = Inject()
    locks: DistributedLock = Inject()
    database: SessionProvider = Inject()

    @post_construct_hook
    async def initialize_dummy_password(self) -> None:
        self._dummy_password_hash = await self.passwords.hash(secrets.token_urlsafe(32))

    @override
    async def login(self, req_vo: AuthLoginReqVO) -> AuthLoginRespVO:
        await self._validate_captcha(req_vo)
        user = await self.authenticate(req_vo.username, req_vo.password)
        if user.must_change_password:
            if req_vo.new_password is None:
                raise ServiceException(ErrorCodeConstants.AUTH_PASSWORD_CHANGE_REQUIRED)
            if req_vo.new_password == req_vo.password:
                raise ServiceException(ErrorCodeConstants.USER_PASSWORD_SAME_AS_OLD)
            if (
                self.settings.default_password is not None
                and req_vo.new_password == self.settings.default_password.get_secret_value()
            ):
                raise ServiceException(ErrorCodeConstants.USER_PASSWORD_SAME_AS_DEFAULT)
            await self.user_service.change_password(user.id, req_vo.new_password)
        if req_vo.social_type is not None:
            social_bind_dto = SocialUserBindReqDTO(
                user_id=user.id,
                user_type=UserTypeEnum.ADMIN.code,
                type=req_vo.social_type,
                code=req_vo.social_code,
                state=req_vo.social_state,
            )
            await self.social_user_service.bind_social_user(social_bind_dto)
        return await self._create_token_after_login_success(
            user.id,
            SystemAuthenticationMapper.normalize_username(user.username),
            LoginLogTypeEnum.LOGIN_USERNAME.code,
        )

    @override
    async def send_sms_code(self, req_vo: AuthSmsSendReqVO) -> int:
        purpose = (
            "password_reset"
            if req_vo.scene == SmsSceneEnum.ADMIN_MEMBER_RESET_PASSWORD.code
            else "login"
        )
        if not await self.captcha_service.verification(req_vo, purpose=purpose):
            raise ServiceException(ErrorCodeConstants.AUTH_REGISTER_CAPTCHA_CODE_ERROR)
        if (
            req_vo.scene == SmsSceneEnum.ADMIN_MEMBER_REGISTER.code
            and not self.settings.user_register_enabled
        ):
            raise ServiceException(ErrorCodeConstants.USER_REGISTER_DISABLED)
        create_ip = RequestContext.current().require_client_ip()
        deliver = True
        bound_user_id: int | None = None
        bound_credential_revision: int | None = None
        if req_vo.scene in (
            SmsSceneEnum.ADMIN_MEMBER_LOGIN.code,
            SmsSceneEnum.ADMIN_MEMBER_RESET_PASSWORD.code,
        ):
            user = await self.authentication.user_by_mobile(req_vo.mobile)
            deliver = user is not None
            if user is not None and req_vo.scene == SmsSceneEnum.ADMIN_MEMBER_RESET_PASSWORD.code:
                deliver = not await self.permission_service.has_any_roles(
                    user.id, RoleCodeEnum.READONLY.code
                )
                if deliver:
                    bound_user_id = user.id
                    bound_credential_revision = user.credential_revision
        sms_req_dto = SmsCodeSendReqDTO(
            mobile=req_vo.mobile,
            scene=req_vo.scene,
            create_ip=create_ip,
            user_id=bound_user_id,
            credential_revision=bound_credential_revision,
        )
        return await self.sms_code_service.send_sms_code(sms_req_dto, deliver=deliver)

    @override
    async def send_bind_mobile_code(self, user_id: int, req_vo: AuthBindMobileSmsSendReqVO) -> int:
        create_ip = RequestContext.current().require_client_ip()
        user = await self.authentication.user_by_id(user_id)
        if user is None:
            raise ServiceException(ErrorCodeConstants.USER_NOT_EXISTS)
        await self.permission_service.require_user_writable(user.id)
        deliver = not await self.authentication.mobile_taken(req_vo.mobile)
        sms_req_dto = SmsCodeSendReqDTO(
            mobile=req_vo.mobile,
            scene=SmsSceneEnum.ADMIN_MEMBER_UPDATE_MOBILE.code,
            create_ip=create_ip,
            user_id=user.id if deliver else None,
            credential_revision=user.credential_revision if deliver else None,
        )
        return await self.sms_code_service.send_sms_code(sms_req_dto, deliver=deliver)

    @override
    async def qr_login(self, identity: LoginSession) -> AuthLoginRespVO:
        user = await self.authentication.user_by_id(int(identity.account_id))
        if user is None or user.status != StatusEnum.ENABLE.code:
            raise ServiceException(ErrorCodeConstants.AUTH_LOGIN_USER_DISABLED)
        if user.must_change_password:
            raise ServiceException(ErrorCodeConstants.AUTH_PASSWORD_CHANGE_REQUIRED)
        return await self._create_token_after_login_success(
            user.id,
            user.username,
            LoginLogTypeEnum.LOGIN_QRCODE.code,
            scopes=sorted(identity.scopes),
        )

    @override
    async def sms_login(self, req_vo: AuthSmsLoginReqVO) -> AuthLoginRespVO:
        used_ip = RequestContext.current().require_client_ip()
        sms_use_dto = SmsCodeUseReqDTO(
            mobile=req_vo.mobile,
            code=req_vo.code,
            scene=SmsSceneEnum.ADMIN_MEMBER_LOGIN.code,
            used_ip=used_ip,
        )
        await self.sms_code_service.use_sms_code(sms_use_dto)
        user = await self.authentication.user_by_mobile(req_vo.mobile)
        if not user:
            raise ServiceException(ErrorCodeConstants.USER_NOT_EXISTS)
        if user.must_change_password:
            raise ServiceException(ErrorCodeConstants.AUTH_PASSWORD_CHANGE_REQUIRED)
        return await self._create_token_after_login_success(
            user.id, req_vo.mobile, LoginLogTypeEnum.LOGIN_MOBILE.code
        )

    @override
    async def bind_mobile(self, user_id: int, req_vo: AuthBindMobileReqVO) -> None:
        used_ip = RequestContext.current().require_client_ip()
        async with self.database.transaction() as session:
            await self.revisions.advance()
            current = (
                await session.scalars(
                    select(AdminUserDO).where(AdminUserDO.id == user_id).with_for_update()
                )
            ).one_or_none()
            if current is None:
                raise ServiceException(ErrorCodeConstants.USER_NOT_EXISTS)
            await self.permission_service.require_user_writable(current.id)
            sms_use_dto = SmsCodeUseReqDTO(
                code=req_vo.code,
                mobile=req_vo.mobile,
                scene=SmsSceneEnum.ADMIN_MEMBER_UPDATE_MOBILE.code,
                used_ip=used_ip,
                user_id=current.id,
                credential_revision=current.credential_revision,
            )
            await self.sms_code_service.use_sms_code(sms_use_dto)
            await self.user_service.bind_verified_mobile(current.id, req_vo.mobile)

    @override
    async def social_login(self, req_vo: AuthSocialLoginReqVO) -> AuthLoginRespVO:
        social_user: SocialUserRespDTO = await self.social_user_service.get_social_user_by_code(
            UserTypeEnum.ADMIN.code, req_vo.type, req_vo.code, req_vo.state
        )
        if not social_user or not social_user.user_id:
            raise ServiceException(ErrorCodeConstants.AUTH_THIRD_LOGIN_NOT_BIND)
        user = await self.authentication.user_by_id(social_user.user_id)
        if not user:
            raise ServiceException(ErrorCodeConstants.USER_NOT_EXISTS)
        if user.must_change_password:
            raise ServiceException(ErrorCodeConstants.AUTH_PASSWORD_CHANGE_REQUIRED)
        return await self._create_token_after_login_success(
            user.id, user.username, LoginLogTypeEnum.LOGIN_SOCIAL.code
        )

    @override
    async def refresh_token(
        self, refresh_token: str, client_id: str, *, access_token: str
    ) -> AuthLoginRespVO:
        rotated = await self.oauth2_token_service.refresh_session_access_token(
            refresh_token,
            access_token,
            client_id,
            domain=self.security_settings.default_domain,
        )
        return AuthConvert.convert_oauth_to_auth_login_resp(rotated)

    @staticmethod
    def _is_valid_opaque_token(token: str) -> bool:
        try:
            OpaqueToken.digest(token)
        except SecurityException as error:
            if error.error_code is SecurityErrorCodes.INVALID:
                return False
            raise
        return True

    @override
    async def logout(self, token: str, log_type: int) -> None:
        OpaqueToken.digest(token)
        async with self.workloads.scope("system.auth.revoke"):
            access_token_data = await self.oauth2_token_service.remove_access_token(
                token, domain=self.security_settings.default_domain
            )
            if access_token_data is not None:
                await self._create_logout_log(
                    access_token_data.user_id, access_token_data.user_type, log_type
                )

    @override
    async def logout_by_refresh_token(self, refresh_token: str, log_type: int) -> None:
        if not self._is_valid_opaque_token(refresh_token):
            return
        async with self.workloads.scope("system.auth.revoke"):
            refresh_token_data = await self.oauth2_token_service.remove_refresh_token(
                refresh_token, domain=self.security_settings.default_domain
            )
            if refresh_token_data is not None:
                await self._create_logout_log(
                    refresh_token_data.user_id, refresh_token_data.user_type, log_type
                )

    @override
    async def logout_session(
        self, access_token: str | None, refresh_token: str | None, log_type: int
    ) -> None:
        """核对并注销当前请求携带的管理端访问令牌与刷新令牌；冲突时零写拒绝，同族仅撤销一次并记一条日志。"""
        if access_token is None and refresh_token is None:
            return
        if refresh_token is None:
            await self.logout(access_token, log_type)
            return
        if access_token is None:
            await self.logout_by_refresh_token(refresh_token, log_type)
            return
        access_well_formed = self._is_valid_opaque_token(access_token)
        refresh_well_formed = self._is_valid_opaque_token(refresh_token)
        if not access_well_formed and not refresh_well_formed:
            raise SecurityException(SecurityErrorCodes.INVALID)
        domain = self.security_settings.default_domain
        if not refresh_well_formed:
            async with self.workloads.scope("system.auth.revoke"):
                access_data = await self.oauth2_token_service.remove_access_token(
                    access_token, domain=domain
                )
                if access_data is None:
                    raise SecurityException(SecurityErrorCodes.INVALID)
                await self._create_logout_log(access_data.user_id, access_data.user_type, log_type)
            return
        if not access_well_formed:
            async with self.workloads.scope("system.auth.revoke"):
                refresh_data = await self.oauth2_token_service.remove_refresh_token(
                    refresh_token, domain=domain
                )
                if refresh_data is None:
                    raise SecurityException(SecurityErrorCodes.INVALID)
                await self._create_logout_log(
                    refresh_data.user_id, refresh_data.user_type, log_type
                )
            return
        async with self.workloads.scope("system.auth.revoke"):
            revoked = await self.oauth2_token_service.revoke_logout_credentials(
                access_token, refresh_token, domain=domain
            )
            if revoked is not None:
                await self._create_logout_log(revoked.user_id, revoked.user_type, log_type)

    @override
    async def register(self, req: AuthRegisterReqVO) -> AuthLoginRespVO:
        if not self.settings.user_register_enabled:
            raise ServiceException(ErrorCodeConstants.USER_REGISTER_DISABLED)
        await self._validate_captcha_for_register(req)
        user_id = await self.user_service.register_user(req)
        return await self._create_token_after_login_success(
            user_id,
            SystemAuthenticationMapper.normalize_username(req.username),
            LoginLogTypeEnum.LOGIN_USERNAME.code,
        )

    @override
    async def reset_password(self, req: AuthResetPasswordReqVO) -> None:
        if req.channel == "email":
            await self._reset_email_password(req.email, req.code, req.password)
        else:
            await self._reset_sms_password(req)

    @override
    async def send_recovery_code(self, req: AuthRecoverySendReqVO) -> int:
        if not await self.captcha_service.verification(req, purpose="password_reset"):
            raise ServiceException(ErrorCodeConstants.AUTH_LOGIN_CAPTCHA_CODE_ERROR)
        if req.channel == "email":
            return await self._send_email_reset_code(req.email)
        create_ip = RequestContext.current().require_client_ip()
        user = await self.authentication.user_by_mobile(req.mobile)
        deliver = user is not None and not await self.permission_service.has_any_roles(
            user.id, RoleCodeEnum.READONLY.code
        )
        return await self.sms_code_service.send_sms_code(
            SmsCodeSendReqDTO(
                mobile=req.mobile,
                scene=SmsSceneEnum.ADMIN_MEMBER_RESET_PASSWORD.code,
                create_ip=create_ip,
                user_id=user.id if deliver else None,
                credential_revision=user.credential_revision if deliver else None,
            ),
            deliver=deliver,
        )

    async def _reset_sms_password(self, req: AuthResetPasswordReqVO) -> None:
        used_ip = RequestContext.current().require_client_ip()
        user = await self.authentication.user_by_mobile(req.mobile)
        if user is None:
            raise ServiceException(ErrorCodeConstants.AUTH_RESET_CODE_INVALID)
        async with self.database.transaction() as session:
            current = (
                await session.scalars(
                    select(AdminUserDO).where(AdminUserDO.id == user.id).with_for_update()
                )
            ).one_or_none()
            if (
                current is None
                or current.mobile != req.mobile
                or current.credential_revision != user.credential_revision
            ):
                raise ServiceException(ErrorCodeConstants.AUTH_RESET_CODE_INVALID)
            sms_req_dto = SmsCodeUseReqDTO(
                code=req.code,
                mobile=req.mobile,
                scene=SmsSceneEnum.ADMIN_MEMBER_RESET_PASSWORD.code,
                used_ip=used_ip,
                user_id=current.id,
                credential_revision=current.credential_revision,
            )
            try:
                await self.sms_code_service.use_sms_code(sms_req_dto)
            except ServiceException as error:
                if error.error_code in {
                    ErrorCodeConstants.SMS_CODE_NOT_FOUND,
                    ErrorCodeConstants.SMS_CODE_NOT_CORRECT,
                    ErrorCodeConstants.SMS_CODE_EXPIRED,
                    ErrorCodeConstants.SMS_CODE_USED,
                    ErrorCodeConstants.SMS_CODE_ATTEMPTS_EXCEEDED,
                }:
                    raise ServiceException(ErrorCodeConstants.AUTH_RESET_CODE_INVALID) from error
                raise
            await self.permission_service.require_user_writable(current.id)
            await self.user_service.change_password(current.id, req.password)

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
        """区分确定未受理的拒绝错误与投递结果未知错误，仅前者作废邮件找回挑战。"""
        if isinstance(error, AfterCommitException):
            leaves = cls._flatten_exception_leaves(error.__cause__)
            return bool(leaves) and all(cls._is_definite_not_accepted(leaf) for leaf in leaves)
        if isinstance(error, MQException):
            return error.error_code.code in cls._DEFINITE_MQ_REJECTION_CODES
        return isinstance(error, (ServiceException, IllegalArgumentException, SecurityException))

    @staticmethod
    def _email_identifier(email: str) -> str:
        return hashlib.sha256(email.casefold().encode()).hexdigest()

    def _email_reset_lock(self, identifier: str):
        return self.locks.with_lock(
            f"system:email-reset:{identifier}",
            client_name="default",
            lease_seconds=45,
            wait_seconds=5,
            critical_section_timeout_seconds=30,
        )

    def _email_code_digest(self, identifier: str, code: str) -> str:
        key = self.settings.message_signing_key
        if key is None or len(key.get_secret_value()) < 32:
            raise SecurityException(SecurityErrorCodes.CONFIGURATION)
        message = f"email-password-reset:{identifier}:{code}"
        return hmac.new(
            key.get_secret_value().encode(), message.encode(), hashlib.sha256
        ).hexdigest()

    async def _send_email_reset_code(self, email: str) -> int:
        """未登记或只读目标统一限流且不投递，不绑定可用于改密的账号凭据。"""
        user = await self.authentication.user_by_email(email)
        if user is not None and await self.permission_service.has_any_roles(
            user.id, RoleCodeEnum.READONLY.code
        ):
            user = None
        identifier = self._email_identifier(email if user is None else user.email)
        async with self._email_reset_lock(identifier):
            now = datetime.now(timezone.utc)
            cached = await self.cache.get(SystemCacheKeyConstants.EMAIL_PASSWORD_RESET, identifier)
            count = 1
            if cached.hit:
                previous = EmailResetStateBO.model_validate(cached.value)
                if now.timestamp() - previous.issued_at < self.reset_settings.resend_seconds:
                    raise ServiceException(ErrorCodeConstants.AUTH_RESET_SEND_LIMIT)
                issued = datetime.fromtimestamp(previous.issued_at, timezone.utc)
                if self.date_utils.to_timezone(issued).date() == self.date_utils.now().date():
                    if previous.daily_count >= self.reset_settings.max_daily:
                        raise ServiceException(ErrorCodeConstants.AUTH_RESET_SEND_LIMIT)
                    count = previous.daily_count + 1
            code = str(secrets.randbelow(1_000_000)).zfill(6)
            state = EmailResetStateBO(
                code_digest=self._email_code_digest(identifier, code),
                user_id=None if user is None else user.id,
                credential_revision=None if user is None else user.credential_revision,
                issued_at=now.timestamp(),
                expires_at=now.timestamp() + self.reset_settings.expire_seconds,
                attempts=0,
                daily_count=count,
            )
            await self.cache.set(
                SystemCacheKeyConstants.EMAIL_PASSWORD_RESET,
                identifier,
                state.model_dump(mode="json", by_alias=False),
            )
            if user is not None:
                try:
                    await self.mail_sender.send_single_mail(
                        MailDispatchBO(
                            mail=user.email,
                            user_id=user.id,
                            user_type=UserTypeEnum.ADMIN.code,
                            template_code=self.reset_settings.mail_template_code,
                            template_params={
                                "code": code,
                                "minutes": math.ceil(self.reset_settings.expire_seconds / 60),
                            },
                            masked_params=("code",),
                            require_delivery=True,
                        )
                    )
                except (BaseBusinessException, TimeoutError, MessageResultUnknown) as error:
                    error_code = (
                        error.error_code.code if isinstance(error, BaseBusinessException) else None
                    )
                    if self._is_definite_not_accepted(error):
                        invalidated = state.model_copy(
                            update={
                                "user_id": None,
                                "credential_revision": None,
                                "invalidated": True,
                            }
                        )
                        await self.cache.set(
                            SystemCacheKeyConstants.EMAIL_PASSWORD_RESET,
                            identifier,
                            invalidated.model_dump(mode="json", by_alias=False),
                        )
                        logger.error(
                            "找回密码邮件确认未受理，已作废挑战 delivery_status=rejected error_type={} code={}",
                            type(error).__name__,
                            error_code,
                        )
                    else:
                        logger.error(
                            "找回密码邮件投递结果未知，保留挑战 delivery_status=unknown error_type={} code={}",
                            type(error).__name__,
                            error_code,
                        )
        return 6

    async def _reset_email_password(self, email: str, code: str, password: str) -> None:
        """锁内核对验证码状态，事务内按行锁复核凭据版本；锁必须包住事务提交。"""
        user = await self.authentication.user_by_email(email)
        identifier = self._email_identifier(email if user is None else user.email)
        async with self._email_reset_lock(identifier):
            cached = await self.cache.get(SystemCacheKeyConstants.EMAIL_PASSWORD_RESET, identifier)
            if not cached.hit:
                raise ServiceException(ErrorCodeConstants.AUTH_RESET_CODE_INVALID)
            state = EmailResetStateBO.model_validate(cached.value)
            now = datetime.now(timezone.utc).timestamp()
            if (
                state.invalidated
                or now >= state.expires_at
                or state.attempts >= self.reset_settings.max_attempts
            ):
                raise ServiceException(ErrorCodeConstants.AUTH_RESET_CODE_INVALID)
            state = state.model_copy(update={"attempts": state.attempts + 1})
            await self.cache.set(
                SystemCacheKeyConstants.EMAIL_PASSWORD_RESET,
                identifier,
                state.model_dump(mode="json", by_alias=False),
                ttl_seconds=math.ceil(state.issued_at + 86400 - now),
            )
            if (
                not hmac.compare_digest(
                    state.code_digest, self._email_code_digest(identifier, code)
                )
                or user is None
                or state.user_id != user.id
                or state.credential_revision != user.credential_revision
            ):
                raise ServiceException(ErrorCodeConstants.AUTH_RESET_CODE_INVALID)
            async with self.database.transaction() as session:
                current = (
                    await session.scalars(
                        select(AdminUserDO).where(AdminUserDO.id == state.user_id).with_for_update()
                    )
                ).one_or_none()
                if (
                    current is None
                    or current.email is None
                    or current.email.casefold() != user.email.casefold()
                    or current.credential_revision != state.credential_revision
                ):
                    raise ServiceException(ErrorCodeConstants.AUTH_RESET_CODE_INVALID)
                await self.permission_service.require_user_writable(current.id)
                # 提交后的凭据版本变化使此码不可复用，保留缓存以继续执行发送频率/日限额。
                await self.user_service.change_password(current.id, password)

    @override
    async def get_permission_info(self, user_id: int) -> AuthPermissionInfoRespVO | None:
        """获取登录用户的权限信息"""
        user = await self.user_service.get_user(user_id)
        if not user:
            return None
        role_ids: set[int] = await self.permission_service.get_user_role_id_list_by_user_id(user_id)
        if not role_ids:
            return AuthConvert.convert_permission_info(user, [], [])
        roles = await self.permission_service.get_enable_user_role_list_by_user_id_from_cache(
            user_id
        )
        if not roles:
            return AuthConvert.convert_permission_info(user, [], [])
        menu_ids: set[int] = await self.permission_service.get_role_menu_list_by_role_ids(
            {role.id for role in roles}
        )
        menu_list = await self.menu_service.get_menu_list_by_ids(menu_ids)
        menu_list = await self.menu_service.filter_disable_menus(menu_list)
        return AuthConvert.convert_permission_info(user, roles, menu_list)

    async def _validate_captcha(self, req_vo: AuthLoginReqVO) -> None:
        """登录验证码校验"""
        if not await self._do_validate_captcha(req_vo):
            await self._create_login_log(
                None,
                req_vo.username,
                LoginLogTypeEnum.LOGIN_USERNAME.code,
                LoggerLoginResultEnum.CAPTCHA_CODE_ERROR.code,
            )
            raise ServiceException(ErrorCodeConstants.AUTH_LOGIN_CAPTCHA_CODE_ERROR)

    async def _get_username(self, user_id: int) -> str | None:
        """获取用户名"""
        if not user_id:
            return None
        user = await self.user_service.get_user(user_id)
        return user.username if user else None

    async def authenticate(self, username: str, password: str):
        normalized_username = SystemAuthenticationMapper.normalize_username(username)
        if self.login_lock_settings.enabled:
            lock_identifier = f"{self.security_settings.default_domain}:{normalized_username}"
            if self.login_lock_settings.scope == "username_ip":
                lock_identifier += "\n" + RequestContext.current().require_client_ip()
            remaining = await self.login_locks.remaining_seconds(lock_identifier)
            if remaining:
                await self._reject_locked_login(username, remaining)
        user = await self.authentication.user_by_username(normalized_username)
        log_type = LoginLogTypeEnum.LOGIN_USERNAME.code
        valid_hash = user is not None and self.passwords.is_valid_hash(user.password)
        if user is not None and not valid_hash:
            logger.warning("登录认证拒绝非法密码哈希 user_id={}", user.id)
        matched = False
        if 1 <= len(password.encode("utf-8")) <= PasswordEncoder.MAX_BYTES:
            matched = await self.passwords.verify(
                password, user.password if valid_hash else self._dummy_password_hash
            )
        if not valid_hash or not matched:
            if self.login_lock_settings.enabled:
                remaining = await self.login_locks.record_failure(lock_identifier)
                if remaining:
                    await self._reject_locked_login(username, remaining)
            await self._create_login_log(
                None if user is None else user.id,
                username,
                log_type,
                LoggerLoginResultEnum.BAD_CREDENTIALS.code,
            )
            raise ServiceException(ErrorCodeConstants.AUTH_LOGIN_BAD_CREDENTIALS)
        if user.status != StatusEnum.ENABLE.code:
            await self._create_login_log(
                user.id, username, log_type, LoggerLoginResultEnum.USER_DISABLED.code
            )
            raise ServiceException(ErrorCodeConstants.AUTH_LOGIN_USER_DISABLED)
        if self.login_lock_settings.enabled:
            remaining = await self.login_locks.record_success(lock_identifier)
            if remaining:
                await self._reject_locked_login(username, remaining)
        return user

    async def _reject_locked_login(self, username: str, remaining_seconds: int) -> None:
        await self._create_login_log(
            None,
            username,
            LoginLogTypeEnum.LOGIN_USERNAME.code,
            LoggerLoginResultEnum.USER_LOCKED.code,
        )
        raise ServiceException(
            ErrorCodeConstants.AUTH_LOGIN_LOCKED, math.ceil(remaining_seconds / 60)
        )

    async def _do_validate_captcha(self, req_vo):
        return await self.captcha_service.verification(req_vo)

    async def _validate_captcha_for_register(self, req):
        if not await self.captcha_service.verification(req, purpose="register"):
            raise ServiceException(ErrorCodeConstants.AUTH_REGISTER_CAPTCHA_CODE_ERROR)

    async def _create_token_after_login_success(
        self,
        user_id: int,
        username: str,
        log_type: int,
        *,
        scopes: list[str] | None = None,
    ) -> AuthLoginRespVO:
        client_id = self.settings.default_client_id.strip()
        if not client_id:
            raise ServiceException(ErrorCodeConstants.OAUTH2_CLIENT_NOT_EXISTS)
        if scopes is None:
            client = await self.oauth2_client_service.validate_client(client_id)
            granted_scopes = list(client.scopes)
        else:
            granted_scopes = list(scopes)
            client = await self.oauth2_client_service.validate_client(
                client_id, scopes=granted_scopes
            )
            if granted_scopes and not set(granted_scopes).issubset(client.scopes):
                raise ServiceException(ErrorCodeConstants.OAUTH2_CLIENT_SCOPE_OVER)
        access_token = await self.oauth2_token_service.create_access_token(
            user_id, UserTypeEnum.ADMIN.code, client_id, granted_scopes
        )
        await self._create_login_log(
            user_id, username, log_type, LoggerLoginResultEnum.SUCCESS.code
        )
        return AuthConvert.convert_oauth_to_auth_login_resp(access_token)

    async def _create_login_log(self, user_id, username, log_type, login_result):
        request = RequestContext.current()
        log = LoginLogCreateReqDTO(
            log_type=log_type,
            trace_id=request.request_id,
            user_id=0 if user_id is None else user_id,
            user_type=UserTypeEnum.ADMIN.code,
            username=username,
            user_agent=request.user_agent,
            user_ip=request.require_client_ip(),
            result=login_result,
            creator="" if user_id is None else str(user_id),
        )
        await self.login_log_service.create_login_log(log)
        if user_id is not None and login_result == LoggerLoginResultEnum.SUCCESS.code:
            await self.user_service.update_user_login(user_id, log.user_ip)

    async def _create_logout_log(self, user_id, user_type, log_type):
        request = RequestContext.current()
        user = (
            await self.authentication.user_by_id(user_id)
            if user_type == UserTypeEnum.ADMIN.code
            else None
        )
        log = LoginLogCreateReqDTO(
            log_type=log_type,
            trace_id=request.request_id,
            user_id=user_id,
            user_type=user_type,
            username="" if user is None else user.username,
            user_agent=request.user_agent,
            user_ip=request.require_client_ip(),
            result=LoggerLoginResultEnum.SUCCESS.code,
            creator=str(user_id),
        )
        await self.login_log_service.create_login_log(log)
