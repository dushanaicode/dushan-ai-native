from __future__ import annotations

from datetime import datetime, timezone
from typing import Collection, override

from pydantic import ValidationError

from framework.common.dates import DateUtils
from framework.common.enums import StatusEnum
from framework.common.exception import IllegalArgumentException, ServiceException
from framework.common.page import PageResult
from framework.starter_database.public import (
    transactional,
)
from framework.starter_di.public import (
    ApplicationContext,
    Inject,
    service,
)
from framework.starter_i18n.public import I18nTranslator
from framework.starter_security.public import (
    BizLogService,
    LogRecordContext,
    LogRecordSpec,
    PasswordEncoder,
    SecurityErrorCodes,
    SecurityException,
    SecuritySettings,
    log_record,
)
from framework.starter_web.public import RequestContext
from module_system.config.password_policy_settings import PasswordPolicySettings
from module_system.config.system_settings import SystemSettings
from module_system.controller.admin.auth.vo.auth.auth_register_req_vo import AuthRegisterReqVO
from module_system.controller.admin.user.vo.profile.user_profile_update_req_vo import (
    UserProfileUpdateReqVO,
)
from module_system.controller.admin.user.vo.user.user_create_req_vo import UserCreateReqVO
from module_system.controller.admin.user.vo.user.user_import_excel_vo import UserImportExcelVO
from module_system.controller.admin.user.vo.user.user_import_resp_vo import UserImportRespVO
from module_system.controller.admin.user.vo.user.user_page_req_vo import UserPageReqVO
from module_system.controller.admin.user.vo.user.user_simple_page_req_vo import (
    UserSimplePageReqVO,
)
from module_system.controller.admin.user.vo.user.user_update_req_vo import UserUpdateReqVO
from module_system.convert.user.user_convert import UserConvert
from module_system.dal.dataobject.user.admin_user_do import AdminUserDO
from module_system.dal.mapper.auth.system_authentication_mapper import SystemAuthenticationMapper
from module_system.dal.mapper.dept.dept_user_post_mapper import DeptUserPostMapper
from module_system.dal.mapper.user.admin_user_mapper import AdminUserMapper
from module_system.definitions.constants.error_code_constants import ErrorCodeConstants
from module_system.definitions.constants.log_record_constants import LogRecordConstants
from module_system.definitions.enums.common.common_sex_enum import CommonSexEnum
from module_system.framework.notification.model.notification_recipient import NotificationRecipient
from module_system.service.auth.password_policy_service import PasswordPolicyService
from module_system.service.dept.dept_service import DeptService
from module_system.service.dept.post_service import PostService
from module_system.service.permission.authorization_revision_service import (
    AuthorizationRevisionService,
)
from module_system.service.permission.permission_cache_service import (
    PermissionCacheService,
)
from module_system.service.permission.permission_service import PermissionService
from module_system.service.permission.system_access_policy_service import (
    SystemAccessPolicyService,
)
from module_system.service.user.admin_user_service import AdminUserService


@service(interface=AdminUserService)
class AdminUserServiceImpl(AdminUserService):
    translator: I18nTranslator = Inject()
    access_policy: SystemAccessPolicyService = Inject()
    log_context: LogRecordContext = Inject()
    user_mapper: AdminUserMapper = Inject()
    password_encoder: PasswordEncoder = Inject()
    password_policy: PasswordPolicyService = Inject()
    password_policy_settings: PasswordPolicySettings = Inject()
    user_post_mapper: DeptUserPostMapper = Inject()
    permission_service: PermissionService = Inject()
    dept_service: DeptService = Inject()
    post_service: PostService = Inject()
    date_utils: DateUtils = Inject()
    permission_cache: PermissionCacheService = Inject()
    settings: SystemSettings = Inject()
    security_settings: SecuritySettings = Inject()
    revisions: AuthorizationRevisionService = Inject()
    authentication: SystemAuthenticationMapper = Inject()

    @override
    @log_record(
        LogRecordSpec(
            sub_type=LogRecordConstants.SYSTEM_USER_CREATE_SUB_TYPE,
            biz_no="{{ user.id }}",
            success=LogRecordConstants.SYSTEM_USER_CREATE_SUCCESS,
            type=LogRecordConstants.SYSTEM_USER_TYPE,
            capture=(),
        )
    )
    @transactional
    async def create_user(self, create_req_vo: UserCreateReqVO) -> int:
        normalized_username = SystemAuthenticationMapper.normalize_username(create_req_vo.username)
        self.password_policy.validate_new_password(create_req_vo.password, normalized_username)
        await self.revisions.advance()
        await self._validate_user_for_create_or_update(
            id=None,
            username=normalized_username,
            mobile=create_req_vo.mobile,
            email=create_req_vo.email,
            dept_id=create_req_vo.dept_id,
            post_ids=create_req_vo.post_ids,
        )
        write_values = create_req_vo.to_write_dict(
            fields={
                "username",
                "nickname",
                "remark",
                "dept_id",
                "post_ids",
                "email",
                "mobile",
                "sex",
                "avatar",
                "password",
            },
            exclude_unset=False,
        )
        write_values["username"] = normalized_username
        user = AdminUserDO(**write_values)
        user.status = StatusEnum.ENABLE.code
        user.password = await self._encode_password(create_req_vo.password)
        user.must_change_password = self.password_policy_settings.force_change_on_admin_create
        await self.user_mapper.insert(user)
        if user.post_ids:
            await self._insert_user_posts(user.id, user.post_ids)
        await self.permission_cache.invalidate_user_caches()
        if self.security_settings.bizlog_enabled:
            self.log_context.put("user", {"id": user.id, "nickname": user.nickname})
        return user.id

    @override
    @transactional
    async def register_user(self, register_req_vo: AuthRegisterReqVO) -> int:
        await self.revisions.advance()
        if not self.settings.user_register_enabled:
            raise ServiceException(ErrorCodeConstants.USER_REGISTER_DISABLED)
        normalized_username = SystemAuthenticationMapper.normalize_username(
            register_req_vo.username
        )
        self.password_policy.validate_new_password(register_req_vo.password, normalized_username)
        await self._validate_user_for_create_or_update(
            id=None,
            username=normalized_username,
            mobile=None,
            email=None,
            dept_id=None,
            post_ids=None,
        )
        user = AdminUserDO(
            username=normalized_username,
            nickname=register_req_vo.nickname,
            dept_id=None,
            post_ids=[],
        )
        user.status = StatusEnum.ENABLE.code
        user.password = await self._encode_password(register_req_vo.password)
        await self.user_mapper.insert(user)
        return user.id

    @override
    @log_record(
        LogRecordSpec(
            sub_type=LogRecordConstants.SYSTEM_USER_UPDATE_SUB_TYPE,
            biz_no="{{ user.id }}",
            success=LogRecordConstants.SYSTEM_USER_UPDATE_SUCCESS,
            type=LogRecordConstants.SYSTEM_USER_TYPE,
            capture=(),
        )
    )
    @transactional
    async def update_user(self, update_req_vo: UserUpdateReqVO) -> None:
        self.access_policy.protect_owner_account(update_req_vo.id)
        if "password" in update_req_vo.model_fields_set:
            raise IllegalArgumentException(
                msg="修改用户不允许直接设置密码，请使用重置密码接口",
                message_key="system.user.password_on_update",
            )
        await self.revisions.advance()
        user = await self._validate_user_exists(update_req_vo.id)
        normalized_username = SystemAuthenticationMapper.normalize_username(update_req_vo.username)
        await self._validate_user_for_create_or_update(
            id=update_req_vo.id,
            username=normalized_username,
            mobile=update_req_vo.mobile,
            email=update_req_vo.email,
            dept_id=update_req_vo.dept_id,
            post_ids=update_req_vo.post_ids,
        )
        old_user_vo = UserConvert.convert_do_to_update_vo(user)
        old_dept_id = user.dept_id
        if self.security_settings.bizlog_enabled:
            self.log_context.put("user", {"id": user.id, "nickname": user.nickname})
        update_values = update_req_vo.to_write_dict(
            fields={
                "id",
                "username",
                "nickname",
                "remark",
                "dept_id",
                "post_ids",
                "email",
                "mobile",
                "sex",
                "avatar",
            }
        )
        update_values["username"] = normalized_username
        update_obj = AdminUserDO(**update_values)
        updated_user = await self.user_mapper.update_by_id(update_obj)
        if "post_ids" in update_req_vo.model_fields_set:
            await self._update_user_post(update_req_vo, updated_user)
        if self.security_settings.bizlog_enabled:
            # BizLogService 仅在 bizlog_enabled 时注册（@conditional），不能字段注入，开启时再查找。
            await ApplicationContext.lookup(BizLogService).record_diff(
                old_user_vo,
                old_user_vo.model_copy(update=update_values),
                formatters=(
                    ("get_dept_by_id", self._dept_label),
                    ("get_post_by_id", self._post_label),
                    ("get_sex", self._sex_label),
                ),
            )
        if old_dept_id != updated_user.dept_id:
            await self.permission_cache.invalidate_user_caches()

    @override
    @transactional
    async def update_user_login(self, id: int, login_ip: str) -> None:
        update_obj = AdminUserDO(
            id=id, login_ip=login_ip, login_date=datetime.now(timezone.utc).replace(tzinfo=None)
        )
        await self.user_mapper.update_by_id(update_obj)

    @override
    @transactional
    async def update_user_profile(self, id: int, req_vo: UserProfileUpdateReqVO) -> None:
        """按提交字段更新基本资料，剔除找回渠道字段，保留省略与显式清空的区别。"""
        self.access_policy.protect_owner_account(id)
        await self.revisions.advance()
        await self._validate_user_exists(id)
        if "nickname" in req_vo.model_fields_set and req_vo.nickname is None:
            raise IllegalArgumentException(
                msg="用户昵称不能为空", message_key="validation.system.nickname_required"
            )
        values = req_vo.to_write_dict(fields={"nickname", "sex", "avatar"})
        if not values:
            return
        if req_vo.avatar is not None:
            values["avatar"] = str(req_vo.avatar)
        await self.user_mapper.update_by_id(AdminUserDO(id=id, **values))

    @override
    @transactional
    async def bind_verified_mobile(self, id: int, mobile: str) -> None:
        """经验证码核验后的专用手机改绑写入，走受控全局主库查重。"""
        self.access_policy.protect_owner_account(id)
        await self.revisions.advance()
        await self._validate_user_exists(id)
        await self._validate_mobile_unique(id, mobile)
        await self.user_mapper.update_by_id(AdminUserDO(id=id, mobile=mobile))

    @override
    @log_record(
        LogRecordSpec(
            sub_type=LogRecordConstants.SYSTEM_USER_UPDATE_PASSWORD_SUB_TYPE,
            biz_no="{{ user.id }}",
            success=LogRecordConstants.SYSTEM_USER_UPDATE_PASSWORD_SUCCESS,
            type=LogRecordConstants.SYSTEM_USER_TYPE,
            capture=(),
        )
    )
    @transactional
    async def update_user_password(self, id: int, password: str) -> None:
        self.access_policy.protect_owner_account(id)
        await self.revisions.advance()
        user = await self._validate_user_exists(id)
        await self.change_password(id, password)
        await self.user_mapper.update_by_condition(
            {"must_change_password": self.password_policy_settings.force_change_on_admin_reset},
            AdminUserDO.id == id,
        )
        if self.security_settings.bizlog_enabled:
            self.log_context.put("user", {"id": user.id, "nickname": user.nickname})

    @override
    @log_record(
        LogRecordSpec(
            sub_type=LogRecordConstants.SYSTEM_USER_DELETE_SUB_TYPE,
            biz_no="{{ user.id }}",
            success=LogRecordConstants.SYSTEM_USER_DELETE_SUCCESS,
            type=LogRecordConstants.SYSTEM_USER_TYPE,
            capture=(),
        )
    )
    @transactional
    async def delete_user(self, id: int) -> None:
        if self.access_policy.is_owner(id):
            raise SecurityException(
                SecurityErrorCodes.DENIED,
                detail="唯一作者账号不能删除",
                message_key="system.user.owner_delete",
            )
        await self.revisions.advance()
        user = await self._validate_user_exists(id)
        await self.user_mapper.delete_by_id(id)
        await self.permission_service.process_user_deleted(id)
        await self.user_post_mapper.delete_by_user_id(id)
        await self.permission_cache.invalidate_user_caches()
        if self.security_settings.bizlog_enabled:
            self.log_context.put("user", {"id": user.id, "nickname": user.nickname})

    @override
    @BizLogService.batch
    @transactional
    async def delete_user_batch(self, ids: list[int]) -> int:
        await self.revisions.advance()
        deleted_count = 0
        for user_id in ids:
            await self.delete_user(user_id)
            deleted_count += 1
        return deleted_count

    @override
    async def get_user_by_username(self, username: str) -> AdminUserDO | None:
        return await self.user_mapper.select_by_username(username)

    @override
    async def get_user_by_mobile(self, mobile: str) -> AdminUserDO | None:
        return await self.user_mapper.select_by_mobile(mobile)

    @override
    async def get_user_page(self, req_vo: UserPageReqVO) -> PageResult[AdminUserDO]:
        user_ids = None
        if req_vo.role_id is not None:
            user_ids = await self.permission_service.get_user_role_id_list_by_role_id(
                {req_vo.role_id}
            )
            if not user_ids:
                return PageResult.empty()
        dept_condition = await self._get_dept_condition(req_vo.dept_id)
        return await self.user_mapper.select_page(req_vo, dept_condition, user_ids)

    @override
    async def get_simple_user_page(self, req_vo: UserSimplePageReqVO) -> PageResult[AdminUserDO]:
        dept_condition = await self._get_dept_condition(req_vo.dept_id)
        return await self.user_mapper.select_simple_page(req_vo, dept_condition)

    @override
    async def get_user(self, id: int) -> AdminUserDO | None:
        return await self.user_mapper.select_by_id(id)

    @override
    async def get_user_list_by_subordinate(self, id: int) -> list[AdminUserDO]:
        """查询所负责部门及子部门的用户，并排除本人。"""
        depts = await self.dept_service.get_dept_list_by_leader_user_id(id)
        if not depts:
            return []
        dept_ids = {dept.id for dept in depts}
        child_depts = await self.dept_service.get_child_dept_list_by_ids(dept_ids)
        dept_ids.update(dept.id for dept in child_depts)
        users = await self.get_user_list_by_dept_ids(dept_ids)
        return [user for user in users if user.id != id]

    @override
    async def get_user_list_by_dept_ids(self, dept_ids: Collection[int]) -> list[AdminUserDO]:
        if not dept_ids:
            return []
        return await self.user_mapper.select_list_by_dept_ids(dept_ids)

    @override
    async def get_user_list_by_post_ids(self, post_ids: Collection[int]) -> list[AdminUserDO]:
        if not post_ids:
            return []
        db_user_posts = await self.user_post_mapper.select_list_by_post_ids(post_ids)
        user_ids = {up.user_id for up in db_user_posts}
        if not user_ids:
            return []
        return await self.user_mapper.select_batch_ids(user_ids)

    @override
    async def get_user_list(self, ids: Collection[int]) -> list[AdminUserDO]:
        if not ids:
            return []
        return await self.user_mapper.select_batch_ids(ids)

    @override
    async def validate_user_list(self, ids: Collection[int]) -> None:
        if not ids:
            return
        users = await self.user_mapper.select_batch_ids(ids)
        user_map = {user.id: user for user in users}
        for id in ids:
            user = user_map.get(id)
            if user is None:
                raise ServiceException(ErrorCodeConstants.USER_NOT_EXISTS)
            if user.status != StatusEnum.ENABLE.code:
                raise ServiceException(ErrorCodeConstants.USER_NOT_EXISTS, user.nickname)

    @override
    async def get_user_list_by_nickname(self, nickname: str) -> list[AdminUserDO]:
        return await self.user_mapper.select_list_by_nickname(nickname)

    @override
    async def is_password_match(self, raw_password: str, encoded_password: str) -> bool:
        return await self.password_encoder.verify(raw_password, encoded_password)

    @override
    @transactional
    async def import_user_list(
        self, import_users: list[UserImportExcelVO], is_update_support: bool
    ) -> UserImportRespVO:
        await self.revisions.advance()
        if not import_users:
            raise ServiceException(ErrorCodeConstants.USER_IMPORT_LIST_IS_EMPTY)
        init_password = (
            None
            if self.settings.default_password is None
            else self.settings.default_password.get_secret_value()
        )
        if not init_password:
            raise ServiceException(ErrorCodeConstants.USER_IMPORT_INIT_PASSWORD)

        def translate(key: str, default: str, *args: object) -> str:
            return self.translator.translate_any_scope(
                key, RequestContext.current().accept_language, default=default, args=args
            )

        resp_vo = UserImportRespVO(create_usernames=[], update_usernames=[], failure_usernames={})
        import_fields = {"username", "nickname", "dept_id", "email", "mobile", "sex"}
        claimed_usernames: dict[str, int | str] = {}
        claimed_mobiles: dict[str, int | str] = {}
        claimed_emails: dict[str, int | str] = {}
        released_mobiles: dict[str, set[int]] = {}
        released_emails: dict[str, set[int]] = {}
        for row_number, import_user in enumerate(import_users, start=1):
            row_key = import_user.username or translate(
                "system.user.import_missing_username",
                f"第 {row_number} 条记录（账号为空）",
                row_number,
            )
            try:
                user_save_vo = UserConvert.convert_import_to_create_vo(import_user, init_password)
            except ValidationError as ex:
                resp_vo.failure_usernames[row_key] = "; ".join(
                    translate(error["type"], error["msg"])
                    if error["type"].startswith("validation.")
                    else error["msg"]
                    for error in ex.errors(include_input=False, include_url=False)
                )
                continue
            normalized_username = SystemAuthenticationMapper.normalize_username(
                user_save_vo.username
            )
            normalized_email = (
                None
                if not user_save_vo.email
                else SystemAuthenticationMapper.normalize_email(user_save_vo.email)
            )
            exist_user = await self.user_mapper.select_by_username(normalized_username)
            if exist_user is not None and not is_update_support:
                resp_vo.failure_usernames[row_key] = translate(
                    "system.user.import_exists", "用户已存在"
                )
                continue
            owner_key: int | str = f"row:{row_number}" if exist_user is None else exist_user.id
            if (
                normalized_username in claimed_usernames
                and claimed_usernames[normalized_username] != owner_key
            ):
                resp_vo.failure_usernames[row_key] = (
                    translate("system.user.import_exists", "用户已存在")
                    if not is_update_support
                    else translate(
                        ErrorCodeConstants.USER_USERNAME_EXISTS.message_key,
                        ErrorCodeConstants.USER_USERNAME_EXISTS.description,
                    )
                )
                continue
            if (
                user_save_vo.mobile
                and user_save_vo.mobile in claimed_mobiles
                and claimed_mobiles[user_save_vo.mobile] != owner_key
            ):
                resp_vo.failure_usernames[row_key] = translate(
                    ErrorCodeConstants.USER_MOBILE_EXISTS.message_key,
                    ErrorCodeConstants.USER_MOBILE_EXISTS.description,
                )
                continue
            if (
                normalized_email
                and normalized_email in claimed_emails
                and claimed_emails[normalized_email] != owner_key
            ):
                resp_vo.failure_usernames[row_key] = translate(
                    ErrorCodeConstants.USER_EMAIL_EXISTS.message_key,
                    ErrorCodeConstants.USER_EMAIL_EXISTS.description,
                )
                continue
            try:
                if exist_user is not None:
                    self.access_policy.protect_owner_account(exist_user.id)
                    if self.access_policy.is_owner(exist_user.id) and import_user.status not in (
                        None,
                        StatusEnum.ENABLE.code,
                    ):
                        raise SecurityException(
                            SecurityErrorCodes.DENIED,
                            detail="唯一作者账号不能停用",
                            message_key="system.user.owner_disable",
                        )
                row_user_id = None if exist_user is None else exist_user.id
                mobile_released = (
                    user_save_vo.mobile is not None and user_save_vo.mobile in released_mobiles
                )
                email_released = (
                    normalized_email is not None and normalized_email in released_emails
                )
                await self._validate_user_for_create_or_update(
                    id=row_user_id,
                    username=normalized_username,
                    mobile=None if mobile_released else user_save_vo.mobile,
                    email=None if email_released else user_save_vo.email,
                    dept_id=user_save_vo.dept_id,
                    post_ids=None,
                )
                if mobile_released and user_save_vo.mobile is not None:
                    excluded = set(released_mobiles[user_save_vo.mobile])
                    if row_user_id is not None:
                        excluded.add(row_user_id)
                    if await self.authentication.mobile_taken_excluding(
                        user_save_vo.mobile, excluded
                    ):
                        raise ServiceException(ErrorCodeConstants.USER_MOBILE_EXISTS)
                if email_released and normalized_email is not None:
                    excluded = set(released_emails[normalized_email])
                    if row_user_id is not None:
                        excluded.add(row_user_id)
                    if await self.authentication.email_taken_excluding(normalized_email, excluded):
                        raise ServiceException(ErrorCodeConstants.USER_EMAIL_EXISTS)
            except (ServiceException, SecurityException) as ex:
                resp_vo.failure_usernames[row_key] = translate(
                    ex.message_key, ex.msg, *ex.format_args
                )
                continue
            values = user_save_vo.to_write_dict(fields=import_fields, exclude_unset=False)
            values["username"] = normalized_username
            import_status = import_user.status
            if import_status is not None:
                if import_status not in (StatusEnum.ENABLE.code, StatusEnum.DISABLE.code):
                    resp_vo.failure_usernames[row_key] = translate(
                        "system.user.import_status_invalid", "账号状态不正确"
                    )
                    continue
            if exist_user is None:
                values["status"] = (
                    StatusEnum.ENABLE.code if import_status is None else import_status
                )
                new_user = AdminUserDO(**values)
                new_user.password = await self._encode_password(init_password)
                new_user.post_ids = []
                new_user.must_change_password = self.password_policy_settings.force_change_on_import
                await self.user_mapper.insert(new_user)
                final_owner: int | str = owner_key if new_user.id is None else new_user.id
                claimed_usernames[normalized_username] = final_owner
                if user_save_vo.mobile:
                    claimed_mobiles[user_save_vo.mobile] = final_owner
                if normalized_email:
                    claimed_emails[normalized_email] = final_owner
                resp_vo.create_usernames.append(import_user.username)
            else:
                prev_mobile = exist_user.mobile
                prev_email = (
                    None
                    if not exist_user.email
                    else SystemAuthenticationMapper.normalize_email(exist_user.email)
                )
                update_user = AdminUserDO(**values)
                update_user.id = exist_user.id
                await self.user_mapper.update_by_id(update_user)
                if import_status is not None:
                    await self._write_user_status_with_revision(exist_user.id, import_status)
                claimed_usernames[normalized_username] = exist_user.id
                if prev_mobile and prev_mobile != user_save_vo.mobile:
                    if claimed_mobiles.get(prev_mobile) == exist_user.id:
                        del claimed_mobiles[prev_mobile]
                    released_mobiles.setdefault(prev_mobile, set()).add(exist_user.id)
                if user_save_vo.mobile:
                    claimed_mobiles[user_save_vo.mobile] = exist_user.id
                if prev_email and prev_email != normalized_email:
                    if claimed_emails.get(prev_email) == exist_user.id:
                        del claimed_emails[prev_email]
                    released_emails.setdefault(prev_email, set()).add(exist_user.id)
                if normalized_email:
                    claimed_emails[normalized_email] = exist_user.id
                resp_vo.update_usernames.append(import_user.username)
        return resp_vo

    @override
    async def get_user_list_by_status(self, status: int) -> list[AdminUserDO]:
        return await self.user_mapper.select_list_by_status(status)

    @override
    async def get_user_count(self) -> int:
        return await self.user_mapper.select_count()

    @override
    async def get_user_info_list_by_ids(self, ids: list[int]) -> list[NotificationRecipient]:
        if not ids:
            return []
        users = await self.user_mapper.select_batch_ids(ids)
        return [
            NotificationRecipient(
                id=user.id, email=user.email, mobile=user.mobile, nickname=user.nickname
            )
            for user in users
        ]

    @override
    async def search_by_keyword(self, keyword: str, limit: int = 20) -> list[AdminUserDO]:
        return await self.user_mapper.select_by_keyword(keyword, limit)

    async def _encode_password(self, password: str) -> str:
        return await self.password_encoder.hash(password)

    async def _validate_user_exists(self, id: int) -> AdminUserDO:
        if id is None:
            raise ServiceException(ErrorCodeConstants.USER_NOT_EXISTS)
        user = await self.user_mapper.select_by_id(id)
        if user is None:
            raise ServiceException(ErrorCodeConstants.USER_NOT_EXISTS)
        return user

    async def _validate_user_for_create_or_update(
        self,
        id: int | None,
        username: str | None,
        mobile: str | None,
        email: str | None,
        dept_id: int | None,
        post_ids: list[int] | None,
    ) -> None:
        await self._validate_username_unique(id, username)
        await self._validate_email_unique(id, email)
        await self._validate_mobile_unique(id, mobile)
        await self._validate_dept_list(dept_id)
        await self._validate_post_list(post_ids)

    async def _validate_dept_list(self, id: int | None) -> None:
        if not id:
            return
        dept = await self.dept_service.get_dept(id)
        if dept is None:
            raise ServiceException(ErrorCodeConstants.DEPT_NOT_FOUND)
        if dept.status != StatusEnum.ENABLE.code:
            raise ServiceException(ErrorCodeConstants.DEPT_NOT_ENABLE, dept.name)

    async def _validate_post_list(self, ids: Collection[int] | None) -> None:
        """仅对已提交的岗位编号复用岗位服务校验。"""
        if ids is not None:
            await self.post_service.validate_post_list(ids)

    async def _validate_username_unique(self, id: int | None, username: str | None) -> None:
        if not username:
            return
        if await self.authentication.username_taken(username, exclude_user_id=id):
            raise ServiceException(ErrorCodeConstants.USER_USERNAME_EXISTS)

    async def _validate_email_unique(self, id: int | None, email: str | None) -> None:
        if not email:
            return
        if await self.authentication.email_taken(email, exclude_user_id=id):
            raise ServiceException(ErrorCodeConstants.USER_EMAIL_EXISTS)

    async def _validate_mobile_unique(self, id: int | None, mobile: str | None) -> None:
        if not mobile:
            return
        if await self.authentication.mobile_taken(mobile, exclude_user_id=id):
            raise ServiceException(ErrorCodeConstants.USER_MOBILE_EXISTS)

    async def _validate_old_password(self, id: int, old_password: str) -> None:
        user = await self.user_mapper.select_by_id(id)
        if not user or not await self.is_password_match(old_password, user.password):
            raise ServiceException(ErrorCodeConstants.USER_PASSWORD_FAILED)

    async def _update_user_post(self, req_vo: UserUpdateReqVO, update_obj: AdminUserDO) -> None:
        user_id = req_vo.id
        db_user_posts = await self.user_post_mapper.select_list_by_user_id(user_id)
        db_post_ids = {item.post_id for item in db_user_posts}
        updated_post_ids = set(update_obj.post_ids or [])
        create_post_ids = updated_post_ids - db_post_ids
        delete_post_ids = db_post_ids - updated_post_ids
        if create_post_ids:
            await self._insert_user_posts(user_id, create_post_ids)
        if delete_post_ids:
            await self.user_post_mapper.delete_by_user_id_and_post_id(
                user_id, list(delete_post_ids)
            )

    async def _get_dept_condition(self, dept_id: int | None) -> set[int]:
        if dept_id is None:
            return set()
        child_depts = await self.dept_service.get_child_dept_list(dept_id)
        dept_ids = {dept.id for dept in child_depts}
        dept_ids.add(dept_id)
        return dept_ids

    async def _insert_user_posts(self, user_id: int, post_ids: Collection[int]) -> None:
        """批量插入用户岗位关联"""
        await self.user_post_mapper.insert_batch_by_user_id(user_id, post_ids)

    @transactional
    async def change_password(self, user_id: int, password: str):
        user = await self._validate_user_exists(user_id)
        self.password_policy.validate_new_password(password, user.username)
        await self.user_mapper.update_by_condition(
            {
                "password": await self.password_encoder.hash(password),
                "credential_revision": AdminUserDO.credential_revision + 1,
                "must_change_password": False,
            },
            AdminUserDO.id == user_id,
        )

    @transactional
    async def update_user_password_by_vo(self, id, req_vo):
        await self._validate_old_password(id, req_vo.old_password)
        await self.change_password(id, req_vo.new_password)

    async def _write_user_status_with_revision(self, user_id: int, status: int) -> None:
        StatusEnum.from_code(status)
        await self.user_mapper.update_by_condition(
            {"status": status, "credential_revision": AdminUserDO.credential_revision + 1},
            AdminUserDO.id == user_id,
        )

    @transactional
    async def update_user_status(self, id, status):
        if self.access_policy.is_owner(id) and status != StatusEnum.ENABLE.code:
            raise SecurityException(
                SecurityErrorCodes.DENIED,
                detail="唯一作者账号不能停用",
                message_key="system.user.owner_disable",
            )
        self.access_policy.protect_owner_account(id)
        await self.revisions.advance()
        await self._validate_user_exists(id)
        await self._write_user_status_with_revision(id, status)

    async def _dept_label(self, value):
        dept_id = int(value)
        item = await self.dept_service.get_dept(dept_id)
        return f"未知部门({dept_id})" if item is None else item.name

    async def _post_label(self, value):
        post_id = int(value)
        item = await self.post_service.get_post(post_id)
        return f"未知岗位({post_id})" if item is None else item.name

    @staticmethod
    def _sex_label(value):
        return CommonSexEnum.from_code(value).label
