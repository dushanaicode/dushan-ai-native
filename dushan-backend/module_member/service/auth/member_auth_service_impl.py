from __future__ import annotations

import math
import secrets
from datetime import datetime, timezone
from typing import override

from loguru import logger

from framework.common.enums import StatusEnum, TerminalEnum, UserTypeEnum
from framework.common.exception import ServiceException
from framework.starter_auth.public import AuthorizationRequest
from framework.starter_database.public import (
    DatabaseErrorCodes,
    DatabaseException,
    transactional,
)
from framework.starter_di.public import Inject, post_construct_hook, service
from framework.starter_security.public import (
    OpaqueToken,
    PasswordEncoder,
    SecurityErrorCodes,
    SecurityException,
)
from framework.starter_web.public import RequestContext
from module_member.config.member_auth_settings import MemberAuthSettings
from module_member.controller.app.auth.vo.app_auth_login_req_vo import AppAuthLoginReqVO
from module_member.controller.app.auth.vo.app_auth_login_resp_vo import AppAuthLoginRespVO
from module_member.controller.app.auth.vo.app_auth_member_sms_send_req_vo import (
    AppAuthMemberSmsSendReqVO,
)
from module_member.controller.app.auth.vo.app_auth_password_policy_resp_vo import (
    AppAuthPasswordPolicyRespVO,
)
from module_member.controller.app.auth.vo.app_auth_sms_login_req_vo import AppAuthSmsLoginReqVO
from module_member.controller.app.auth.vo.app_auth_sms_send_req_vo import AppAuthSmsSendReqVO
from module_member.controller.app.auth.vo.app_auth_sms_validate_req_vo import (
    AppAuthSmsValidateReqVO,
)
from module_member.controller.app.auth.vo.app_auth_social_login_req_vo import (
    AppAuthSocialLoginReqVO,
)
from module_member.controller.app.auth.vo.app_auth_social_provider_resp_vo import (
    AppAuthSocialProviderRespVO,
)
from module_member.controller.app.auth.vo.app_auth_weixin_jsapi_signature_resp_vo import (
    AppAuthWeixinJsapiSignatureRespVO,
)
from module_member.controller.app.social.vo.app_social_user_bind_req_vo import (
    AppSocialUserBindReqVO,
)
from module_member.dal.dataobject.identity.member_identity_do import MemberIdentityDO
from module_member.dal.dataobject.user.member_user_do import MemberUserDO
from module_member.dal.mapper.identity.member_identity_mapper import MemberIdentityMapper
from module_member.dal.mapper.user.member_user_mapper import MemberUserMapper
from module_member.definitions.constants.error_code_constants import ErrorCodeConstants
from module_member.definitions.enums.identity.member_identity_type_enum import (
    MemberIdentityTypeEnum,
)
from module_member.service.auth.member_auth_service import MemberAuthService
from module_member.service.segment.member_segment_service import MemberSegmentService
from module_member.service.social.member_social_user_service import MemberSocialUserService
from module_member.service.user.member_user_service import DELETION_COOLING_PERIOD
from module_system.api.auth.auth_security_api import AuthSecurityApi
from module_system.api.auth.workload_api import WorkloadApi
from module_system.api.logger.dto.login_log_create_req_dto import LoginLogCreateReqDTO
from module_system.api.logger.login_log_api import LoginLogApi
from module_system.api.oauth2.dto.oauth2_access_token_resp_dto import OAuth2AccessTokenRespDTO
from module_system.api.oauth2.oauth2_token_api import OAuth2TokenApi
from module_system.api.sms.dto.code.sms_code_send_req_dto import SmsCodeSendReqDTO
from module_system.api.sms.dto.code.sms_code_use_req_dto import SmsCodeUseReqDTO
from module_system.api.sms.dto.code.sms_code_validate_req_dto import SmsCodeValidateReqDTO
from module_system.api.sms.sms_code_api import SmsCodeApi
from module_system.api.social.dto.social_user_resp_dto import SocialUserRespDTO
from module_system.api.social.social_client_api import SocialClientApi
from module_system.api.social.social_user_api import SocialUserApi
from module_system.definitions.constants.error_code_constants import (
    ErrorCodeConstants as SystemErrorCodeConstants,
)
from module_system.definitions.enums.logger.logger_login_result_enum import LoggerLoginResultEnum
from module_system.definitions.enums.logger.login_log_type_enum import LoginLogTypeEnum
from module_system.definitions.enums.sms.sms_scene_enum import SmsSceneEnum
from module_system.definitions.enums.social.social_type_enum import SocialTypeEnum


@service(interface=MemberAuthService)
class MemberAuthServiceImpl(MemberAuthService):
    """App 端会员认证服务实现。"""

    MEMBER_DOMAIN = "member"
    SOCIAL_CALLBACK_PATH = "/app-api/member/auth/social-callback"
    WECHAT_SOCIAL_TYPES = frozenset(
        {
            SocialTypeEnum.WECHAT_MP.code,
            SocialTypeEnum.WECHAT_OPEN.code,
            SocialTypeEnum.WECHAT_MINI_PROGRAM.code,
        }
    )
    _RESET_SMS_CODE_ERRORS = frozenset(
        {
            SystemErrorCodeConstants.SMS_CODE_NOT_FOUND,
            SystemErrorCodeConstants.SMS_CODE_NOT_CORRECT,
            SystemErrorCodeConstants.SMS_CODE_EXPIRED,
            SystemErrorCodeConstants.SMS_CODE_USED,
            SystemErrorCodeConstants.SMS_CODE_ATTEMPTS_EXCEEDED,
        }
    )

    member_user_mapper: MemberUserMapper = Inject()
    member_identity_mapper: MemberIdentityMapper = Inject()
    member_social_user_service: MemberSocialUserService = Inject()
    member_segment_service: MemberSegmentService = Inject()
    oauth2_token_api: OAuth2TokenApi = Inject()
    sms_code_api: SmsCodeApi = Inject()
    social_client_api: SocialClientApi = Inject()
    social_user_api: SocialUserApi = Inject()
    login_log_api: LoginLogApi = Inject()
    auth_security_api: AuthSecurityApi = Inject()
    workloads: WorkloadApi = Inject()
    passwords: PasswordEncoder = Inject()
    settings: MemberAuthSettings = Inject()

    @post_construct_hook
    async def initialize_dummy_password(self) -> None:
        """启动时预生成防计时枚举的虚拟密码哈希。"""
        self._dummy_password_hash = await self.passwords.hash(secrets.token_urlsafe(32))

    @override
    def get_password_policy(self) -> AppAuthPasswordPolicyRespVO:
        """读取系统统一的密码长度与字节上限策略。"""
        policy = self.auth_security_api.get_password_policy()
        return AppAuthPasswordPolicyRespVO(min_length=policy.min_length, max_bytes=policy.max_bytes)

    @override
    async def get_social_providers(self) -> list[AppAuthSocialProviderRespVO]:
        """获取已启用的会员浏览器社交登录渠道列表。"""
        providers = await self.social_client_api.get_login_providers(UserTypeEnum.MEMBER.code)
        return [AppAuthSocialProviderRespVO.model_validate(item) for item in providers]

    @override
    async def login(self, req_vo: AppAuthLoginReqVO) -> AppAuthLoginRespVO:
        """校验验证码、登录锁与密码后签发会员令牌，不自动建号。"""
        if not await self.auth_security_api.verify_captcha(req_vo.verification, purpose="login"):
            await self._create_login_log(
                None,
                req_vo.mobile,
                LoginLogTypeEnum.LOGIN_MOBILE.code,
                LoggerLoginResultEnum.CAPTCHA_CODE_ERROR.code,
            )
            raise ServiceException(ErrorCodeConstants.AUTH_LOGIN_CAPTCHA_CODE_ERROR)
        user_id, revision = await self._authenticate_mobile_password(req_vo.mobile, req_vo.password)
        return await self._create_token_after_login_success(
            user_id,
            req_vo.mobile,
            LoginLogTypeEnum.LOGIN_MOBILE.code,
            req_vo.client_id,
            login_req=req_vo,
            verified_revision=revision,
        )

    @override
    async def sms_login(self, req_vo: AppAuthSmsLoginReqVO) -> AppAuthLoginRespVO:
        """消费短信验证码并登录；未注册手机号自动创建会员与手机凭证。"""
        terminal = self._current_terminal()
        client_ip = RequestContext.current().require_client_ip()
        # 登录码不绑定凭据版本，消费前从主库取值，避免在途登录沿用变更后的版本。
        user = await self.member_user_mapper.select_by_mobile(req_vo.mobile)
        if user is not None:
            user_id, mobile, revision = user.id, user.mobile, user.credential_revision
        await self.sms_code_api.use_sms_code(
            SmsCodeUseReqDTO(
                mobile=req_vo.mobile,
                code=req_vo.code,
                scene=SmsSceneEnum.MEMBER_LOGIN.code,
                used_ip=client_ip,
            )
        )
        if user is None:
            try:
                user = await self._get_or_create_member_by_mobile(
                    req_vo.mobile, client_ip, terminal
                )
            except DatabaseException as error:
                if error.error_code is not DatabaseErrorCodes.UNIQUE_VIOLATION:
                    raise
                recovered = await self.member_user_mapper.select_by_mobile(req_vo.mobile)
                if recovered is None or recovered.mobile != req_vo.mobile:
                    raise
                user = recovered
            user_id, mobile, revision = user.id, user.mobile, user.credential_revision
        if user.status != StatusEnum.ENABLE.code:
            await self._create_login_log(
                user_id,
                mobile,
                LoginLogTypeEnum.LOGIN_SMS.code,
                LoggerLoginResultEnum.USER_DISABLED.code,
            )
            raise ServiceException(ErrorCodeConstants.AUTH_LOGIN_USER_DISABLED)
        return await self._create_token_after_login_success(
            user_id,
            mobile,
            LoginLogTypeEnum.LOGIN_SMS.code,
            req_vo.client_id,
            login_req=req_vo,
            verified_revision=revision,
        )

    @override
    async def send_sms_code(self, req_vo: AppAuthSmsSendReqVO) -> int:
        """校验行为验证码并发送匿名短信码；忘记密码场景绑定启用会员主体与凭据版本，未注册或禁用静默不投递。"""
        if req_vo.scene not in AppAuthSmsSendReqVO.ANONYMOUS_SCENES:
            raise ServiceException(ErrorCodeConstants.AUTH_SMS_SCENE_NOT_ALLOWED)
        purpose = (
            "password_reset" if req_vo.scene == SmsSceneEnum.MEMBER_RESET_PASSWORD.code else "login"
        )
        if not await self.auth_security_api.verify_captcha(req_vo.verification, purpose=purpose):
            raise ServiceException(ErrorCodeConstants.AUTH_LOGIN_CAPTCHA_CODE_ERROR)
        deliver = True
        bound_user_id: int | None = None
        bound_credential_revision: int | None = None
        if req_vo.scene == SmsSceneEnum.MEMBER_RESET_PASSWORD.code:
            user = await self.member_user_mapper.select_by_mobile(req_vo.mobile)
            if user is not None and user.status == StatusEnum.ENABLE.code:
                deliver = True
                bound_user_id = user.id
                bound_credential_revision = user.credential_revision
            else:
                deliver = False
        return await self.sms_code_api.send_sms_code(
            SmsCodeSendReqDTO(
                mobile=req_vo.mobile,
                scene=req_vo.scene,
                create_ip=RequestContext.current().require_client_ip(),
                user_id=bound_user_id,
                credential_revision=bound_credential_revision,
            ),
            deliver=deliver,
        )

    @override
    async def send_member_sms_code(self, user_id: int, req_vo: AppAuthMemberSmsSendReqVO) -> int:
        """已登录会员发送修改手机、修改密码或注销账号短信验证码，投递时绑定当前主体与凭据版本。"""
        if req_vo.scene not in AppAuthMemberSmsSendReqVO.AUTHENTICATED_SCENES:
            raise ServiceException(ErrorCodeConstants.AUTH_SMS_SCENE_NOT_ALLOWED)
        user = await self.member_user_mapper.select_by_id(user_id)
        if user is None:
            raise ServiceException(ErrorCodeConstants.USER_NOT_EXISTS)
        if user.status != StatusEnum.ENABLE.code:
            raise ServiceException(ErrorCodeConstants.AUTH_LOGIN_USER_DISABLED)
        deliver = True
        if req_vo.scene != SmsSceneEnum.MEMBER_UPDATE_MOBILE.code:
            if not user.mobile:
                raise ServiceException(ErrorCodeConstants.USER_MOBILE_NOT_EXISTS)
            target_mobile = user.mobile
        elif req_vo.mobile is None:
            if not user.mobile:
                raise ServiceException(ErrorCodeConstants.USER_MOBILE_NOT_EXISTS)
            target_mobile = user.mobile
        else:
            target_mobile = req_vo.mobile
            existing = await self.member_user_mapper.select_by_mobile(target_mobile)
            deliver = existing is None or existing.id == user.id
        bound_user_id = user.id if deliver else None
        bound_credential_revision = user.credential_revision if deliver else None
        return await self.sms_code_api.send_sms_code(
            SmsCodeSendReqDTO(
                mobile=target_mobile,
                scene=req_vo.scene,
                create_ip=RequestContext.current().require_client_ip(),
                user_id=bound_user_id,
                credential_revision=bound_credential_revision,
            ),
            deliver=deliver,
        )

    @override
    async def validate_sms_code(self, req_vo: AppAuthSmsValidateReqVO) -> None:
        """校验公开入口允许的会员短信验证码是否有效（不消费）。"""
        if req_vo.scene not in AppAuthSmsSendReqVO.ANONYMOUS_SCENES:
            raise ServiceException(ErrorCodeConstants.AUTH_SMS_SCENE_NOT_ALLOWED)
        if req_vo.scene == SmsSceneEnum.MEMBER_RESET_PASSWORD.code:
            user = await self.member_user_mapper.select_by_mobile(req_vo.mobile)
            if user is None or user.status != StatusEnum.ENABLE.code:
                raise ServiceException(ErrorCodeConstants.AUTH_RESET_CODE_INVALID)
            try:
                await self.sms_code_api.validate_sms_code(
                    SmsCodeValidateReqDTO(
                        mobile=req_vo.mobile,
                        code=req_vo.code,
                        scene=req_vo.scene,
                        user_id=user.id,
                        credential_revision=user.credential_revision,
                    )
                )
            except ServiceException as error:
                if error.error_code in self._RESET_SMS_CODE_ERRORS:
                    raise ServiceException(ErrorCodeConstants.AUTH_RESET_CODE_INVALID) from error
                raise
            return
        await self.sms_code_api.validate_sms_code(
            SmsCodeValidateReqDTO(
                mobile=req_vo.mobile,
                code=req_vo.code,
                scene=req_vo.scene,
            )
        )

    @override
    async def get_social_authorize_url(
        self, social_type: int, redirect_uri: str, *, binding: str
    ) -> AuthorizationRequest:
        """调用社交客户端接口生成会员浏览器授权跳转请求。"""
        return await self.social_client_api.get_authorize_url(
            social_type,
            UserTypeEnum.MEMBER.code,
            redirect_uri,
            binding=binding,
            callback_path=self.SOCIAL_CALLBACK_PATH,
        )

    @override
    async def relay_social_callback(self, parameters: list[tuple[str, str]]) -> str:
        """转交第三方 OAuth 表单或查询回调至前端地址。"""
        return await self.social_client_api.relay_callback(parameters)

    @override
    async def social_login(self, req_vo: AppAuthSocialLoginReqVO) -> AppAuthLoginRespVO:
        """校验社交授权码完成登录；未绑定时自动创建会员与身份凭证并完成绑定。"""
        terminal = self._current_terminal()
        social_user: SocialUserRespDTO = await self.social_user_api.get_social_user_by_code(
            UserTypeEnum.MEMBER.code, req_vo.type, req_vo.code, req_vo.state
        )
        if not social_user.openid:
            raise ServiceException(ErrorCodeConstants.AUTH_SOCIAL_USER_NOT_FOUND)
        if social_user.user_id is not None:
            user = await self.member_user_mapper.select_by_id(social_user.user_id)
            if user is None:
                raise ServiceException(ErrorCodeConstants.USER_NOT_EXISTS)
            if user.status != StatusEnum.ENABLE.code:
                await self._create_login_log(
                    user.id,
                    self._log_account_name(user),
                    LoginLogTypeEnum.LOGIN_SOCIAL.code,
                    LoggerLoginResultEnum.USER_DISABLED.code,
                )
                raise ServiceException(ErrorCodeConstants.AUTH_LOGIN_USER_DISABLED)
        else:
            try:
                user = await self._create_member_for_social_login(
                    req_vo.type,
                    social_user,
                    req_vo.code,
                    req_vo.state,
                    RequestContext.current().require_client_ip(),
                    terminal,
                )
            except DatabaseException as error:
                if error.error_code is not DatabaseErrorCodes.UNIQUE_VIOLATION:
                    raise
                user = await self._recover_social_signup_member(req_vo.type, social_user.openid)
                if user is None:
                    raise
                if user.status != StatusEnum.ENABLE.code:
                    await self._create_login_log(
                        user.id,
                        self._log_account_name(user),
                        LoginLogTypeEnum.LOGIN_SOCIAL.code,
                        LoggerLoginResultEnum.USER_DISABLED.code,
                    )
                    raise ServiceException(ErrorCodeConstants.AUTH_LOGIN_USER_DISABLED) from error
        return await self._create_token_after_login_success(
            user.id,
            self._log_account_name(user),
            LoginLogTypeEnum.LOGIN_SOCIAL.code,
            req_vo.client_id,
            openid=social_user.openid,
        )

    @override
    async def refresh_token(
        self, refresh_token: str, client_id: str | None = None
    ) -> AppAuthLoginRespVO:
        """按会员域轮换刷新令牌并返回新的登录凭据；未显式传客户端时沿用已验证刷新记录绑定的客户端。"""
        if client_id is not None and not client_id.strip():
            raise SecurityException(SecurityErrorCodes.INVALID)
        token = await self.oauth2_token_api.refresh_access_token(
            refresh_token, client_id, domain=self.MEMBER_DOMAIN
        )
        return self._to_login_resp(token)

    @override
    async def logout(self, token: str, log_type: int) -> None:
        """在撤销工作负载内按会员访问令牌注销会话族。"""
        OpaqueToken.digest(token)
        async with self.workloads.scope("member.auth.revoke"):
            access_token_data = await self.oauth2_token_api.remove_access_token(
                token, domain=self.MEMBER_DOMAIN
            )
            if access_token_data is not None:
                await self._create_logout_log(
                    access_token_data.user_id, access_token_data.user_type, log_type
                )

    @override
    async def logout_by_refresh_token(self, refresh_token: str, log_type: int) -> None:
        """在撤销工作负载内按会员刷新令牌注销会话族。"""
        if not self._is_valid_opaque_token(refresh_token):
            return
        async with self.workloads.scope("member.auth.revoke"):
            refresh_token_data = await self.oauth2_token_api.remove_refresh_token(
                refresh_token, domain=self.MEMBER_DOMAIN
            )
            if refresh_token_data is not None:
                await self._create_logout_log(
                    refresh_token_data.user_id, refresh_token_data.user_type, log_type
                )

    @override
    async def logout_session(
        self, access_token: str | None, refresh_token: str | None, log_type: int
    ) -> None:
        """核对并注销当前请求携带的会员访问令牌与刷新令牌；双凭据冲突时原子回滚并拒绝。"""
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
        if not refresh_well_formed:
            async with self.workloads.scope("member.auth.revoke"):
                access_data = await self.oauth2_token_api.remove_access_token(
                    access_token, domain=self.MEMBER_DOMAIN
                )
                if access_data is None:
                    raise SecurityException(SecurityErrorCodes.INVALID)
                await self._create_logout_log(access_data.user_id, access_data.user_type, log_type)
            return
        if not access_well_formed:
            async with self.workloads.scope("member.auth.revoke"):
                refresh_data = await self.oauth2_token_api.remove_refresh_token(
                    refresh_token, domain=self.MEMBER_DOMAIN
                )
                if refresh_data is None:
                    raise SecurityException(SecurityErrorCodes.INVALID)
                await self._create_logout_log(
                    refresh_data.user_id, refresh_data.user_type, log_type
                )
            return
        async with self.workloads.scope("member.auth.revoke"):
            await self._revoke_dual_credentials(access_token, refresh_token, log_type)

    @transactional
    async def _revoke_dual_credentials(
        self, access_token: str, refresh_token: str, log_type: int
    ) -> None:
        """同事务核销双凭据：主体或会话族不一致时抛出异常并回滚全部撤销，同会话族仅记一次登出日志。"""
        access_data = await self.oauth2_token_api.remove_access_token(
            access_token, domain=self.MEMBER_DOMAIN
        )
        refresh_data = await self.oauth2_token_api.remove_refresh_token(
            refresh_token, domain=self.MEMBER_DOMAIN
        )
        if (
            access_data is not None
            and refresh_data is not None
            and (
                access_data.user_id != refresh_data.user_id
                or access_data.user_type != refresh_data.user_type
                or access_data.family_id != refresh_data.family_id
            )
        ):
            raise SecurityException(SecurityErrorCodes.INVALID)
        revoked = access_data if access_data is not None else refresh_data
        if revoked is not None:
            await self._create_logout_log(revoked.user_id, revoked.user_type, log_type)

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
    async def create_weixin_jsapi_signature(self, url: str) -> AppAuthWeixinJsapiSignatureRespVO:
        """调用社交客户端接口生成会员端微信公众号 JSAPI 签名。"""
        signature = await self.social_client_api.create_wx_mp_jsapi_signature(
            UserTypeEnum.MEMBER.code, url
        )
        return AppAuthWeixinJsapiSignatureRespVO.model_validate(signature)

    async def _authenticate_mobile_password(self, mobile: str, password: str) -> tuple[int, int]:
        """核验登录锁、密码哈希（含虚拟哈希防计时枚举）与账号启用状态。"""
        client_ip = RequestContext.current().require_client_ip()
        remaining = await self.auth_security_api.check_login_lock(
            self.MEMBER_DOMAIN, mobile, client_ip
        )
        if remaining:
            await self._reject_locked_login(mobile, remaining)
        user = await self.member_user_mapper.select_by_mobile(mobile)
        log_type = LoginLogTypeEnum.LOGIN_MOBILE.code
        valid_hash = (
            user is not None and bool(user.password) and self.passwords.is_valid_hash(user.password)
        )
        if user is not None and user.password and not valid_hash:
            logger.warning("会员登录拒绝非法密码哈希 user_id={}", user.id)
        # 与待验证的密码哈希一起取值，签发时再与锁内的凭据版本比对。
        credentials = (user.id, user.credential_revision) if valid_hash else None
        matched = False
        if 1 <= len(password.encode("utf-8")) <= PasswordEncoder.MAX_BYTES:
            target_hash = user.password if valid_hash else self._dummy_password_hash
            matched = await self.passwords.verify(password, target_hash)
        if credentials is None or not matched:
            remaining = await self.auth_security_api.record_login_failure(
                self.MEMBER_DOMAIN, mobile, client_ip
            )
            if remaining:
                await self._reject_locked_login(mobile, remaining)
            await self._create_login_log(
                None if user is None else user.id,
                mobile,
                log_type,
                LoggerLoginResultEnum.BAD_CREDENTIALS.code,
            )
            raise ServiceException(ErrorCodeConstants.AUTH_LOGIN_BAD_CREDENTIALS)
        if user.status != StatusEnum.ENABLE.code:
            await self._create_login_log(
                user.id, mobile, log_type, LoggerLoginResultEnum.USER_DISABLED.code
            )
            raise ServiceException(ErrorCodeConstants.AUTH_LOGIN_USER_DISABLED)
        remaining = await self.auth_security_api.record_login_success(
            self.MEMBER_DOMAIN, mobile, client_ip
        )
        if remaining:
            await self._reject_locked_login(mobile, remaining)
        return credentials

    async def _reject_locked_login(self, account: str, remaining_seconds: int) -> None:
        """记录锁定日志并抛出会员登录锁定业务异常。"""
        await self._create_login_log(
            None,
            account,
            LoginLogTypeEnum.LOGIN_MOBILE.code,
            LoggerLoginResultEnum.USER_LOCKED.code,
        )
        raise ServiceException(
            ErrorCodeConstants.AUTH_LOGIN_LOCKED, math.ceil(remaining_seconds / 60)
        )

    @transactional
    async def _get_or_create_member_by_mobile(
        self, mobile: str, register_ip: str, register_terminal: int
    ) -> MemberUserDO:
        """按手机号查询会员，不存在时同事务创建 member_user 与 member_identity。"""
        user = await self.member_user_mapper.select_by_mobile(mobile)
        if user is not None:
            return user
        now = datetime.now(timezone.utc).replace(tzinfo=None)
        created = await self.member_user_mapper.insert(
            MemberUserDO(
                mobile=mobile,
                nickname=f"用户{mobile[-4:]}",
                status=StatusEnum.ENABLE.code,
                credential_revision=1,
                register_ip=register_ip,
                register_terminal=register_terminal,
                point=0,
                experience=0,
                tag_ids=[],
            )
        )
        await self.member_identity_mapper.insert(
            MemberIdentityDO(
                user_id=created.id,
                identity_type=MemberIdentityTypeEnum.MOBILE.code,
                identifier=mobile,
                verified=True,
                verified_time=now,
            )
        )
        await self.member_segment_service.invalidate_all_enabled_segments()
        return created

    @transactional
    async def _create_member_for_social_login(
        self,
        social_type: int,
        social_user: SocialUserRespDTO,
        code: str,
        state: str,
        register_ip: str,
        register_terminal: int,
    ) -> MemberUserDO:
        """同事务创建社交注册会员、身份凭证并写入已认证社交账号绑定关系。"""
        now = datetime.now(timezone.utc).replace(tzinfo=None)
        raw_nickname = (social_user.nickname or "").strip()
        nickname = raw_nickname[:30] if raw_nickname else f"会员{secrets.token_hex(4)}"
        # 社交首登不导入未在本系统登记的外部头像地址，也不截断外部 URL。
        created = await self.member_user_mapper.insert(
            MemberUserDO(
                nickname=nickname,
                avatar=None,
                status=StatusEnum.ENABLE.code,
                credential_revision=1,
                register_ip=register_ip,
                register_terminal=register_terminal,
                point=0,
                experience=0,
                tag_ids=[],
            )
        )
        identity_type = (
            MemberIdentityTypeEnum.WECHAT.code
            if social_type in self.WECHAT_SOCIAL_TYPES
            else MemberIdentityTypeEnum.SOCIAL.code
        )
        await self.member_identity_mapper.insert(
            MemberIdentityDO(
                user_id=created.id,
                identity_type=identity_type,
                identifier=f"{social_type}:{social_user.openid}",
                verified=True,
                verified_time=now,
                extra={"social_type": social_type, "openid": social_user.openid},
            )
        )
        await self.social_user_api.bind_authenticated_social_user(
            user_id=created.id,
            user_type=UserTypeEnum.MEMBER.code,
            social_type=social_type,
            openid=social_user.openid,
            code=code,
            state=state,
        )
        await self.member_segment_service.invalidate_all_enabled_segments()
        return created

    async def _recover_social_signup_member(
        self, social_type: int, openid: str
    ) -> MemberUserDO | None:
        """社交首登并发撞唯一约束时，仅按本地身份与权威社交绑定双核验重读对应会员。"""
        identity_type = (
            MemberIdentityTypeEnum.WECHAT.code
            if social_type in self.WECHAT_SOCIAL_TYPES
            else MemberIdentityTypeEnum.SOCIAL.code
        )
        identity = await self.member_identity_mapper.select_by_type_and_identifier(
            identity_type, f"{social_type}:{openid}"
        )
        if identity is None:
            return None
        bound = await self.social_user_api.get_social_user_by_user_id(
            UserTypeEnum.MEMBER.code, identity.user_id, social_type
        )
        if bound is None or bound.openid != openid:
            return None
        return await self.member_user_mapper.select_by_id(identity.user_id)

    async def _bind_optional_social(
        self,
        user_id: int,
        social_type: int | None,
        social_code: str | None,
        social_state: str | None,
    ) -> str | None:
        """登录时若携带社交授权信息，则复用统一绑定服务同事务维护外部绑定与本地身份。"""
        if social_type is None:
            return None
        return await self.member_social_user_service.bind_social_user(
            user_id,
            AppSocialUserBindReqVO(
                type=social_type,
                code=social_code,
                state=social_state,
            ),
        )

    @transactional
    async def _create_token_after_login_success(
        self,
        user_id: int,
        account_name: str,
        log_type: int,
        client_id: str | None,
        *,
        login_req: AppAuthLoginReqVO | AppAuthSmsLoginReqVO | None = None,
        verified_revision: int | None = None,
        openid: str | None = None,
    ) -> AppAuthLoginRespVO:
        """签发会员域访问令牌、记录成功登录日志并更新会员最后登录信息。"""
        resolved_client_id = self.settings.default_client_id if client_id is None else client_id
        # 与申请和到期执行共用会员行锁，签发失败时一起回滚撤销动作。
        user = await self.member_user_mapper.select_by_id_for_update(user_id)
        if user is None or user.status != StatusEnum.ENABLE.code:
            raise ServiceException(ErrorCodeConstants.AUTH_LOGIN_USER_DISABLED)
        if login_req is not None and (
            user.mobile != account_name or user.credential_revision != verified_revision
        ):
            raise ServiceException(ErrorCodeConstants.AUTH_LOGIN_BAD_CREDENTIALS)
        cancelled = user.deletion_requested_at is not None
        if cancelled:
            now = datetime.now(timezone.utc).replace(tzinfo=None)
            if (
                log_type
                not in (LoginLogTypeEnum.LOGIN_MOBILE.code, LoginLogTypeEnum.LOGIN_SMS.code)
                or user.deletion_requested_at <= now - DELETION_COOLING_PERIOD
            ):
                raise ServiceException(ErrorCodeConstants.AUTH_LOGIN_USER_DISABLED)
            await self.member_user_mapper.update_by_id(
                MemberUserDO(id=user_id, deletion_requested_at=None)
            )
        if login_req is not None:
            openid = await self._bind_optional_social(
                user_id, login_req.social_type, login_req.social_code, login_req.social_state
            )
        token = await self.oauth2_token_api.issue_login_token(
            user_id, UserTypeEnum.MEMBER.code, resolved_client_id
        )
        await self._create_login_log(
            user_id, account_name, log_type, LoggerLoginResultEnum.SUCCESS.code
        )
        response = self._to_login_resp(token, openid=openid)
        response.deletion_cancelled = cancelled
        return response

    async def _create_login_log(
        self, user_id: int | None, username: str, log_type: int, login_result: int
    ) -> None:
        """记录会员登录日志；成功时刷新会员最后登录 IP 与时间。"""
        request = RequestContext.current()
        client_ip = request.require_client_ip()
        log = LoginLogCreateReqDTO(
            log_type=log_type,
            trace_id=request.request_id,
            user_id=0 if user_id is None else user_id,
            user_type=UserTypeEnum.MEMBER.code,
            username=username,
            user_agent=request.user_agent,
            user_ip=client_ip,
            result=login_result,
            creator="" if user_id is None else str(user_id),
        )
        await self.login_log_api.create_login_log(log)
        if user_id is not None and login_result == LoggerLoginResultEnum.SUCCESS.code:
            await self._record_login_success_info(user_id, client_ip)

    @transactional
    async def _record_login_success_info(self, user_id: int, client_ip: str) -> None:
        """同事务刷新会员最后登录 IP 与时间，并登记 login_date 分群缓存提交后失效。"""
        await self.member_user_mapper.update_login_info(
            user_id, client_ip, datetime.now(timezone.utc).replace(tzinfo=None)
        )
        await self.member_segment_service.invalidate_segments_by_fields(("login_date",))

    async def _create_logout_log(self, user_id: int, user_type: int, log_type: int) -> None:
        """记录会员登出日志。"""
        request = RequestContext.current()
        user = (
            await self.member_user_mapper.select_by_id(user_id)
            if user_type == UserTypeEnum.MEMBER.code
            else None
        )
        log = LoginLogCreateReqDTO(
            log_type=log_type,
            trace_id=request.request_id,
            user_id=user_id,
            user_type=user_type,
            username="" if user is None else self._log_account_name(user),
            user_agent=request.user_agent,
            user_ip=request.require_client_ip(),
            result=LoggerLoginResultEnum.SUCCESS.code,
            creator=str(user_id),
        )
        await self.login_log_api.create_login_log(log)

    @staticmethod
    def _log_account_name(user: MemberUserDO) -> str:
        """优先记录手机号，无手机号时回退昵称或会员编号。"""
        return user.mobile or user.nickname or str(user.id)

    @staticmethod
    def _current_terminal() -> int:
        """仅接受客户端可声明的终端编码，未知终端仅用于历史数据展示。"""
        header = RequestContext.current().connection.headers.get("terminal")
        for terminal in TerminalEnum:
            if terminal is not TerminalEnum.UNKNOWN and header == str(terminal.code):
                return terminal.code
        raise ServiceException(ErrorCodeConstants.AUTH_TERMINAL_INVALID)

    @staticmethod
    def _to_login_resp(
        token: OAuth2AccessTokenRespDTO, *, openid: str | None = None
    ) -> AppAuthLoginRespVO:
        """将 OAuth2 令牌 DTO 转换为会员登录响应 VO。"""
        expires_ms = int(token.expires_time.replace(tzinfo=timezone.utc).timestamp() * 1000)
        refresh_expires_ms = int(
            token.refresh_expires_time.replace(tzinfo=timezone.utc).timestamp() * 1000
        )
        return AppAuthLoginRespVO(
            user_id=token.user_id,
            access_token=token.access_token,
            refresh_token=token.refresh_token,
            expires_time=expires_ms,
            refresh_expires_time=refresh_expires_ms,
            openid=openid,
        )
