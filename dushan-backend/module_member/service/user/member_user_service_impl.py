from __future__ import annotations

from collections.abc import Collection, Mapping
from datetime import datetime, time, timedelta, timezone
from typing import override

from loguru import logger
from sqlalchemy.exc import SQLAlchemyError

from framework.common.enums import StatusEnum, UserTypeEnum
from framework.common.exception import (
    BaseBusinessException,
    IllegalArgumentException,
    ServiceException,
)
from framework.common.page import PageResult
from framework.starter_database.public import (
    DatabaseErrorCodes,
    DatabaseException,
    SessionProvider,
    transactional,
)
from framework.starter_di.public import ApplicationContext, Inject, service
from framework.starter_security.public import PasswordEncoder
from framework.starter_web.public import RequestContext
from module_infra.api.file.file_api import FileApi
from module_infra.api.logger.api_log_retention_api import ApiLogRetentionApi
from module_member.controller.admin.user.vo.member_user_page_req_vo import MemberUserPageReqVO
from module_member.controller.admin.user.vo.member_user_simple_page_req_vo import (
    MemberUserSimplePageReqVO,
)
from module_member.controller.admin.user.vo.member_user_update_req_vo import MemberUserUpdateReqVO
from module_member.controller.app.user.vo.app_member_user_reset_password_req_vo import (
    AppMemberUserResetPasswordReqVO,
)
from module_member.controller.app.user.vo.app_member_user_update_mobile_req_vo import (
    AppMemberUserUpdateMobileReqVO,
)
from module_member.controller.app.user.vo.app_member_user_update_password_req_vo import (
    AppMemberUserUpdatePasswordReqVO,
)
from module_member.controller.app.user.vo.app_member_user_update_req_vo import (
    AppMemberUserUpdateReqVO,
)
from module_member.dal.dataobject.address.member_address_do import MemberAddressDO
from module_member.dal.dataobject.identity.member_identity_do import MemberIdentityDO
from module_member.dal.dataobject.user.member_user_do import MemberUserDO
from module_member.dal.mapper.address.member_address_mapper import MemberAddressMapper
from module_member.dal.mapper.identity.member_identity_mapper import MemberIdentityMapper
from module_member.dal.mapper.user.member_user_mapper import MemberUserMapper
from module_member.definitions.constants.error_code_constants import ErrorCodeConstants
from module_member.definitions.enums.identity.member_identity_type_enum import (
    MemberIdentityTypeEnum,
)
from module_member.service.config.member_config_service import MemberConfigService
from module_member.service.group.member_group_service import MemberGroupService
from module_member.service.identity.member_identity_service import MemberIdentityService
from module_member.service.segment.member_segment_service import MemberSegmentService
from module_member.service.tag.member_tag_service import MemberTagService
from module_member.service.user.member_user_service import (
    DELETION_COOLING_PERIOD,
    MemberUserService,
)
from module_member.spi.member.member_retention_provider import MemberRetentionProvider
from module_system.api.auth.auth_security_api import AuthSecurityApi
from module_system.api.oauth2.oauth2_token_api import OAuth2TokenApi
from module_system.api.retention.system_retention_api import SystemRetentionApi
from module_system.api.sms.dto.code.sms_code_use_req_dto import SmsCodeUseReqDTO
from module_system.api.sms.sms_code_api import SmsCodeApi
from module_system.api.social.dto.social_user_unbind_req_dto import SocialUserUnbindReqDTO
from module_system.api.social.social_user_api import SocialUserApi
from module_system.definitions.constants.error_code_constants import (
    ErrorCodeConstants as SystemErrorCodeConstants,
)
from module_system.definitions.enums.sms.sms_scene_enum import SmsSceneEnum
from module_system.definitions.enums.social.social_type_enum import SocialTypeEnum


@service(interface=MemberUserService)
class MemberUserServiceImpl(MemberUserService):
    """会员用户核心业务服务实现。"""

    _ADMIN_UPDATE_FIELDS = frozenset(
        {
            "mobile",
            "email",
            "status",
            "nickname",
            "avatar",
            "name",
            "sex",
            "birthday",
            "area_id",
            "mark",
            "tag_ids",
            "group_id",
        }
    )
    _ADMIN_PROFILE_FIELDS = _ADMIN_UPDATE_FIELDS - {"status", "tag_ids"}
    _APP_UPDATE_FIELDS = frozenset({"nickname", "avatar", "sex"})
    _RESET_SMS_CODE_ERRORS = frozenset(
        {
            SystemErrorCodeConstants.SMS_CODE_NOT_FOUND,
            SystemErrorCodeConstants.SMS_CODE_NOT_CORRECT,
            SystemErrorCodeConstants.SMS_CODE_EXPIRED,
            SystemErrorCodeConstants.SMS_CODE_USED,
            SystemErrorCodeConstants.SMS_CODE_ATTEMPTS_EXCEEDED,
        }
    )

    database: SessionProvider = Inject()
    address_mapper: MemberAddressMapper = Inject()
    identity_mapper: MemberIdentityMapper = Inject()
    social_user_api: SocialUserApi = Inject()
    member_user_mapper: MemberUserMapper = Inject()
    member_config_service: MemberConfigService = Inject()
    system_retention_api: SystemRetentionApi = Inject()
    api_log_retention_api: ApiLogRetentionApi = Inject()
    member_identity_service: MemberIdentityService = Inject()
    member_group_service: MemberGroupService = Inject()
    member_tag_service: MemberTagService = Inject()
    member_segment_service: MemberSegmentService = Inject()
    auth_security_api: AuthSecurityApi = Inject()
    file_api: FileApi = Inject()
    sms_code_api: SmsCodeApi = Inject()
    oauth2_token_api: OAuth2TokenApi = Inject()
    passwords: PasswordEncoder = Inject()

    @override
    async def get_user(self, user_id: int) -> MemberUserDO | None:
        """按编号查询会员用户。"""
        return await self.member_user_mapper.select_by_id(user_id)

    @override
    async def get_user_list(self, ids: Collection[int]) -> list[MemberUserDO]:
        """按编号集合批量查询会员用户。"""
        return await self.member_user_mapper.select_by_ids(ids)

    @override
    async def get_user_by_mobile(self, mobile: str) -> MemberUserDO | None:
        """按手机号查询会员用户。"""
        return await self.member_user_mapper.select_by_mobile(mobile)

    @override
    async def get_user_list_by_nickname(self, nickname: str) -> list[MemberUserDO]:
        """按昵称模糊查询会员用户列表。"""
        return await self.member_user_mapper.select_list_by_nickname_like(nickname)

    @override
    async def get_user_page(self, page_req_vo: MemberUserPageReqVO) -> PageResult[MemberUserDO]:
        """按多维可选条件分页查询会员用户。"""
        return await self.member_user_mapper.select_page(page_req_vo)

    @override
    async def get_simple_user_page(
        self, page_req_vo: MemberUserSimplePageReqVO
    ) -> PageResult[MemberUserDO]:
        """按昵称或手机号关键词分页查询会员精简列表。"""
        return await self.member_user_mapper.select_simple_page(page_req_vo)

    @override
    async def update_user(self, update_req_vo: MemberUserUpdateReqVO) -> None:
        """管理后台更新会员资料，校验关联与唯一性，禁用时递增凭据版本并吊销令牌。"""
        values = update_req_vo.to_write_dict(fields=self._ADMIN_UPDATE_FIELDS, exclude_unset=True)
        try:
            await self._update_user_tx(update_req_vo.id, values)
        except DatabaseException as error:
            if error.error_code is DatabaseErrorCodes.UNIQUE_VIOLATION:
                await self._raise_member_contact_conflict(update_req_vo.id, values, error)
            raise

    @transactional
    async def _update_user_tx(self, user_id: int, values: dict[str, object]) -> None:
        user = await self.member_user_mapper.select_by_id_for_update(user_id)
        if user is None:
            raise ServiceException(ErrorCodeConstants.USER_NOT_EXISTS)
        if not values:
            return
        if "birthday" in values and values["birthday"] is not None:
            values["birthday"] = datetime.combine(values["birthday"], time.min)
        await self._apply_admin_updates(user, dict(values))

    @override
    @transactional
    async def update_user_status(self, user_id: int, status: int) -> None:
        """管理后台仅更新会员状态，禁用时递增凭据版本并吊销令牌。"""
        self._validate_positive_int(user_id, "会员编号必须为正整数")
        if StatusEnum.get_by_code(status) is None:
            raise IllegalArgumentException(msg="会员状态不在允许范围内")
        user = await self.member_user_mapper.select_by_id_for_update(user_id)
        if user is None:
            raise ServiceException(ErrorCodeConstants.USER_NOT_EXISTS)
        if user.status == status:
            return
        becoming_disabled = status == StatusEnum.DISABLE.code
        values: dict[str, object] = {"status": status}
        if becoming_disabled:
            values["credential_revision"] = user.credential_revision + 1
        await self.member_user_mapper.update_by_id(MemberUserDO(id=user.id, **values))
        if becoming_disabled:
            await self.oauth2_token_api.revoke_user_tokens(user.id, UserTypeEnum.MEMBER.code)
            await self._close_member(user.id)
        await self.member_segment_service.invalidate_segments_by_fields(("status",))

    @override
    async def update_user_profile(self, update_req_vo: MemberUserUpdateReqVO) -> None:
        """管理后台仅更新会员基础资料与分组，拒绝携带状态或标签字段。"""
        if update_req_vo.model_fields_set & {"status", "tag_ids"}:
            raise IllegalArgumentException(msg="会员资料更新入口不允许修改状态或标签")
        values = update_req_vo.to_write_dict(fields=self._ADMIN_PROFILE_FIELDS, exclude_unset=True)
        try:
            await self._update_user_tx(update_req_vo.id, values)
        except DatabaseException as error:
            if error.error_code is DatabaseErrorCodes.UNIQUE_VIOLATION:
                await self._raise_member_contact_conflict(update_req_vo.id, values, error)
            raise

    @override
    @transactional
    async def update_user_tags(self, user_id: int, tag_ids: Collection[int]) -> None:
        """管理后台仅更新会员标签集合，空集合表示显式清空。"""
        self._validate_positive_int(user_id, "会员编号必须为正整数")
        if not isinstance(tag_ids, Collection) or isinstance(
            tag_ids, (str, bytes, bytearray, Mapping)
        ):
            raise IllegalArgumentException(msg="会员标签编号集合格式不正确")
        validated_ids: list[int] = []
        for tag_id in tag_ids:
            self._validate_positive_int(tag_id, "会员标签编号必须为正整数")
            validated_ids.append(tag_id)
        user = await self.member_user_mapper.select_by_id_for_update(user_id)
        if user is None:
            raise ServiceException(ErrorCodeConstants.USER_NOT_EXISTS)
        unique_ids = sorted(set(validated_ids))
        if unique_ids:
            await self.member_tag_service.validate_tag_list(unique_ids)
        next_tag_ids = [str(tag_id) for tag_id in unique_ids]
        if next_tag_ids == user.tag_ids:
            return
        await self.member_user_mapper.update_by_id(MemberUserDO(id=user.id, tag_ids=next_tag_ids))
        await self.member_segment_service.invalidate_segments_by_fields(("tag_ids",))

    @override
    @transactional
    async def update_user_by_app(self, user_id: int, req_vo: AppMemberUserUpdateReqVO) -> None:
        """App 端按白名单字段修改会员本人基础资料。"""
        user = await self.member_user_mapper.select_by_id_for_update(user_id)
        if user is None:
            raise ServiceException(ErrorCodeConstants.USER_NOT_EXISTS)
        values = req_vo.to_write_dict(fields=self._APP_UPDATE_FIELDS, exclude_unset=True)
        if not values:
            return
        if "avatar" in values:
            avatar = values["avatar"]
            if avatar is not None and avatar != user.avatar:
                if not await self.file_api.is_public_image_url(avatar):
                    raise ServiceException(ErrorCodeConstants.USER_AVATAR_INVALID)
        await self.member_user_mapper.update_by_id(MemberUserDO(id=user.id, **values))
        await self.member_segment_service.invalidate_segments_by_fields(tuple(values.keys()))

    @override
    @transactional
    async def update_user_mobile(
        self, user_id: int, req_vo: AppMemberUserUpdateMobileReqVO
    ) -> None:
        """App 端修改手机号：与找回密码保持一致锁序，锁内复核状态与版本，消费短信码并同步身份凭证。"""
        user = await self._lock_user_for_mobile_update(user_id)
        if user is None:
            raise ServiceException(ErrorCodeConstants.USER_NOT_EXISTS)
        if user.status != StatusEnum.ENABLE.code:
            raise ServiceException(ErrorCodeConstants.AUTH_LOGIN_USER_DISABLED)
        if req_vo.mobile != user.mobile:
            await self._validate_mobile_unique(user.id, req_vo.mobile)

        client_ip = RequestContext.current().require_client_ip()
        if user.mobile:
            if not req_vo.old_code:
                raise IllegalArgumentException(
                    msg="原手机验证码不能为空", message_key="member.user.old_mobile_code_required"
                )
            await self.sms_code_api.use_sms_code(
                SmsCodeUseReqDTO(
                    mobile=user.mobile,
                    code=req_vo.old_code,
                    scene=SmsSceneEnum.MEMBER_UPDATE_MOBILE.code,
                    used_ip=client_ip,
                    user_id=user.id,
                    credential_revision=user.credential_revision,
                )
            )
        await self.sms_code_api.use_sms_code(
            SmsCodeUseReqDTO(
                mobile=req_vo.mobile,
                code=req_vo.code,
                scene=SmsSceneEnum.MEMBER_UPDATE_MOBILE.code,
                used_ip=client_ip,
                user_id=user.id,
                credential_revision=user.credential_revision,
            )
        )
        await self._update_member_row(user.id, {"mobile": req_vo.mobile})
        await self.member_identity_service.replace_user_identity(
            user.id,
            MemberIdentityTypeEnum.MOBILE.code,
            req_vo.mobile,
            verified=True,
        )
        await self.member_segment_service.invalidate_segments_by_fields(("mobile",))

    @override
    @transactional
    async def update_user_password(
        self, user_id: int, req_vo: AppMemberUserUpdatePasswordReqVO
    ) -> None:
        """App 端已登录会员改密：锁内复核状态与版本，消费短信码，递增凭据版本并吊销令牌。"""
        user = await self.member_user_mapper.select_by_id_for_update(user_id)
        if user is None:
            raise ServiceException(ErrorCodeConstants.USER_NOT_EXISTS)
        if user.status != StatusEnum.ENABLE.code:
            raise ServiceException(ErrorCodeConstants.AUTH_LOGIN_USER_DISABLED)
        if not user.mobile:
            raise ServiceException(ErrorCodeConstants.USER_MOBILE_NOT_EXISTS)
        self.auth_security_api.validate_new_password(req_vo.password, user.mobile)
        await self.sms_code_api.use_sms_code(
            SmsCodeUseReqDTO(
                mobile=user.mobile,
                code=req_vo.code,
                scene=SmsSceneEnum.MEMBER_UPDATE_PASSWORD.code,
                used_ip=RequestContext.current().require_client_ip(),
                user_id=user.id,
                credential_revision=user.credential_revision,
            )
        )
        encoded = await self.passwords.hash(req_vo.password)
        await self.member_user_mapper.update_by_id(
            MemberUserDO(
                id=user.id,
                password=encoded,
                credential_revision=user.credential_revision + 1,
            )
        )
        await self.oauth2_token_api.revoke_user_tokens(user.id, UserTypeEnum.MEMBER.code)

    @override
    @transactional
    async def request_deletion(self, user_id: int, code: str) -> None:
        """锁内消费绑定当前会员和凭据版本的验证码，重复申请不延长冷静期。"""
        user = await self.member_user_mapper.select_by_id_for_update(user_id)
        if user is None:
            raise ServiceException(ErrorCodeConstants.USER_NOT_EXISTS)
        if user.deletion_requested_at is not None:
            return
        if user.status != StatusEnum.ENABLE.code:
            raise ServiceException(ErrorCodeConstants.AUTH_LOGIN_USER_DISABLED)
        if not user.mobile:
            raise ServiceException(ErrorCodeConstants.USER_MOBILE_NOT_EXISTS)
        await self.sms_code_api.use_sms_code(
            SmsCodeUseReqDTO(
                mobile=user.mobile,
                code=code,
                scene=SmsSceneEnum.MEMBER_DELETE_ACCOUNT.code,
                used_ip=RequestContext.current().require_client_ip(),
                user_id=user.id,
                credential_revision=user.credential_revision,
            )
        )
        await self.member_user_mapper.update_by_id(
            MemberUserDO(
                id=user.id,
                deletion_requested_at=datetime.now(timezone.utc).replace(tzinfo=None),
                credential_revision=user.credential_revision + 1,
            )
        )
        await self.oauth2_token_api.revoke_user_tokens(user.id, UserTypeEnum.MEMBER.code)

        await self._close_member(user.id)

    @staticmethod
    async def _close_member(member_id: int) -> None:
        provider = ApplicationContext.current().container.get_optional(MemberRetentionProvider)
        if provider is not None:
            await provider.close_member(member_id)

    @override
    async def delete_due_users(self, now: datetime) -> tuple[int, int]:
        """每个会员单独提交。锁内再次确认仍到期，跳过已撤销或重新申请的会员。"""
        cutoff = now.astimezone(timezone.utc).replace(tzinfo=None) - DELETION_COOLING_PERIOD
        completed = failed = 0
        for user_id in await self.member_user_mapper.select_due_deletion_ids(cutoff):
            try:
                async with self.database.transaction(propagation="requires_new"):
                    user = await self.member_user_mapper.select_by_id_for_update(user_id)
                    if (
                        user is None
                        or user.deletion_requested_at is None
                        or user.deletion_requested_at > cutoff
                    ):
                        continue
                    await self._anonymize_user(user)
                completed += 1
            except (BaseBusinessException, SQLAlchemyError, LookupError, ValueError, RuntimeError):
                failed += 1
                logger.error("MEMBER_DELETION_FAILED")
        return completed, failed

    async def _anonymize_user(self, user: MemberUserDO) -> None:
        """清空本人资料与身份，保留不可登录的会员主键供业务流水引用。"""
        member_type = UserTypeEnum.MEMBER.code
        await self.oauth2_token_api.revoke_user_tokens(user.id, member_type)
        for provider in SocialTypeEnum:
            binding = await self.social_user_api.get_social_user_by_user_id(
                member_type, user.id, provider.code
            )
            if binding is not None:
                await self.social_user_api.unbind_social_user(
                    SocialUserUnbindReqDTO(
                        user_id=user.id,
                        user_type=member_type,
                        social_type=provider.code,
                        openid=binding.openid,
                    )
                )
        # 包括已软删除的旧地址、历史手机号和第三方身份。
        await self.address_mapper.purge_by_condition(MemberAddressDO.user_id == user.id)
        await self.identity_mapper.purge_by_condition(MemberIdentityDO.user_id == user.id)
        await self.member_user_mapper.update_by_id(
            MemberUserDO(
                id=user.id,
                status=StatusEnum.DISABLE.code,
                credential_revision=user.credential_revision + 1,
                deletion_requested_at=None,
                deletion_completed_at=datetime.now(timezone.utc).replace(tzinfo=None),
                username=None,
                mobile=None,
                email=None,
                password=None,
                register_ip=None,
                register_terminal=None,
                login_ip=None,
                login_date=None,
                nickname=None,
                avatar=None,
                name=None,
                sex=None,
                birthday=None,
                area_id=None,
                mark=None,
                tag_ids=[],
                group_id=None,
            )
        )
        await self._close_member(user.id)
        await self.member_user_mapper.delete_by_id(user.id)
        await self.member_segment_service.invalidate_all_enabled_segments()

    @override
    async def clean_retained_records(self, now: datetime, batch_size: int) -> int:
        """按本次任务启动时的配置逐批清理，保留去身份的会员和业务流水。"""
        config = await self.member_config_service.get_config()
        if config is None or config.deletion_retention_days < 180:
            raise IllegalArgumentException(msg="注销后保留天数必须至少为 180 天")
        current = now.astimezone(timezone.utc).replace(tzinfo=None)
        if config.deletion_retention_days >= current.toordinal():
            return 0
        cutoff = current - timedelta(days=config.deletion_retention_days)
        provider = ApplicationContext.current().container.get_optional(MemberRetentionProvider)
        after_id = count = 0
        while ids := await self.member_user_mapper.select_retention_due_ids(
            cutoff, after_id, batch_size
        ):
            count += await self.system_retention_api.purge_member_records(ids, batch_size)
            count += await self.api_log_retention_api.purge_member_logs(ids, batch_size)
            if provider is not None:
                count += await provider.purge_member_messages(ids, batch_size)
            after_id = ids[-1]
        return count

    @override
    @transactional
    async def reset_user_password(self, req_vo: AppMemberUserResetPasswordReqVO) -> None:
        """App 端公开重置密码：先按手机号行锁核对当前归属与启用状态，再消费绑定主体与版本的短信码。"""
        user = await self.member_user_mapper.select_by_mobile_for_update(req_vo.mobile)
        if user is None or user.status != StatusEnum.ENABLE.code or user.mobile != req_vo.mobile:
            raise ServiceException(ErrorCodeConstants.AUTH_RESET_CODE_INVALID)
        sms_req_dto = SmsCodeUseReqDTO(
            mobile=req_vo.mobile,
            code=req_vo.code,
            scene=SmsSceneEnum.MEMBER_RESET_PASSWORD.code,
            used_ip=RequestContext.current().require_client_ip(),
            user_id=user.id,
            credential_revision=user.credential_revision,
        )
        try:
            await self.sms_code_api.use_sms_code(sms_req_dto)
        except ServiceException as error:
            if error.error_code in self._RESET_SMS_CODE_ERRORS:
                raise ServiceException(ErrorCodeConstants.AUTH_RESET_CODE_INVALID) from error
            raise
        self.auth_security_api.validate_new_password(req_vo.password, req_vo.mobile)
        encoded = await self.passwords.hash(req_vo.password)
        await self.member_user_mapper.update_by_id(
            MemberUserDO(
                id=user.id,
                password=encoded,
                credential_revision=user.credential_revision + 1,
            )
        )
        await self.oauth2_token_api.revoke_user_tokens(user.id, UserTypeEnum.MEMBER.code)

    async def _apply_admin_updates(self, user: MemberUserDO, values: dict[str, object]) -> None:
        if (
            user.deletion_requested_at is not None
            and "mobile" in values
            and values["mobile"] != user.mobile
        ):
            raise ServiceException(ErrorCodeConstants.USER_MOBILE_DELETION_PENDING)
        if "mobile" in values and values["mobile"] is not None:
            await self._validate_mobile_unique(user.id, values["mobile"])
        if "email" in values and values["email"] is not None:
            await self._validate_email_unique(user.id, values["email"])
        if "group_id" in values and values["group_id"] is not None:
            await self.member_group_service.lock_group_for_assignment(
                values["group_id"], require_enabled=values["group_id"] != user.group_id
            )
        if "tag_ids" in values:
            raw_tag_ids = values["tag_ids"]
            if raw_tag_ids is None:
                values["tag_ids"] = []
            else:
                await self.member_tag_service.validate_tag_list(raw_tag_ids)
                values["tag_ids"] = [str(tag_id) for tag_id in sorted(set(raw_tag_ids))]

        becoming_disabled = (
            "status" in values
            and values["status"] == StatusEnum.DISABLE.code
            and user.status != StatusEnum.DISABLE.code
        )
        if becoming_disabled:
            values["credential_revision"] = user.credential_revision + 1

        old_mobile = user.mobile
        old_email = user.email
        await self._update_member_row(user.id, values)

        if "mobile" in values and values["mobile"] != old_mobile:
            await self.member_identity_service.replace_user_identity(
                user.id,
                MemberIdentityTypeEnum.MOBILE.code,
                values["mobile"],
                verified=True,
            )
        if "email" in values and values["email"] != old_email:
            await self.member_identity_service.replace_user_identity(
                user.id,
                MemberIdentityTypeEnum.EMAIL.code,
                values["email"],
                verified=False,
            )
        if becoming_disabled:
            await self.oauth2_token_api.revoke_user_tokens(user.id, UserTypeEnum.MEMBER.code)
            await self._close_member(user.id)
        await self.member_segment_service.invalidate_segments_by_fields(tuple(values.keys()))

    async def _lock_user_for_mobile_update(self, user_id: int) -> MemberUserDO | None:
        """已绑定手机号时按手机号二级索引到主键加锁（与找回密码同序），未绑定或已变更时按主键行锁。"""
        probe = await self.member_user_mapper.select_by_id(user_id)
        if probe is None:
            return None
        if probe.mobile:
            locked_by_mobile = await self.member_user_mapper.select_by_mobile_for_update(
                probe.mobile
            )
            if locked_by_mobile is not None and locked_by_mobile.id == user_id:
                return locked_by_mobile
        return await self.member_user_mapper.select_by_id_for_update(user_id)

    async def _update_member_row(self, user_id: int, values: dict[str, object]) -> None:
        try:
            await self.member_user_mapper.update_by_id(MemberUserDO(id=user_id, **values))
        except DatabaseException as error:
            if error.error_code is DatabaseErrorCodes.UNIQUE_VIOLATION:
                updating_mobile = "mobile" in values and values["mobile"] is not None
                updating_email = "email" in values and values["email"] is not None
                if updating_mobile and not updating_email:
                    raise ServiceException(
                        ErrorCodeConstants.USER_MOBILE_USED, values["mobile"]
                    ) from error
                if updating_email and not updating_mobile:
                    raise ServiceException(
                        ErrorCodeConstants.USER_EMAIL_USED, values["email"]
                    ) from error
            raise

    @staticmethod
    def _validate_positive_int(value: object, message: str) -> None:
        if isinstance(value, bool) or not isinstance(value, int) or value <= 0:
            raise IllegalArgumentException(msg=message)

    async def _raise_member_contact_conflict(
        self, user_id: int, values: dict[str, object], error: DatabaseException
    ) -> None:
        """事务外主库复查手机号或邮箱唯一冲突，避免在已中止事务上继续执行查询。"""
        mobile = values["mobile"] if "mobile" in values else None
        if isinstance(mobile, str):
            existing = await self.member_user_mapper.select_by_mobile(mobile)
            if existing is not None and existing.id != user_id:
                raise ServiceException(ErrorCodeConstants.USER_MOBILE_USED, mobile) from error
        email = values["email"] if "email" in values else None
        if isinstance(email, str):
            existing = await self.member_user_mapper.select_by_email(email)
            if existing is not None and existing.id != user_id:
                raise ServiceException(ErrorCodeConstants.USER_EMAIL_USED, email) from error
        raise error

    async def _validate_mobile_unique(self, user_id: int, mobile: str) -> None:
        existing = await self.member_user_mapper.select_by_mobile(mobile)
        if existing is not None and existing.id != user_id:
            raise ServiceException(ErrorCodeConstants.USER_MOBILE_USED, mobile)

    async def _validate_email_unique(self, user_id: int, email: str) -> None:
        existing = await self.member_user_mapper.select_by_email(email)
        if existing is not None and existing.id != user_id:
            raise ServiceException(ErrorCodeConstants.USER_EMAIL_USED, email)
