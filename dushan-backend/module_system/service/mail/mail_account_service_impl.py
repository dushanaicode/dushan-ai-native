from __future__ import annotations

from typing import override

from framework.common.exception import (
    GlobalErrorCodeConstants,
    IllegalArgumentException,
    ServiceException,
)
from framework.common.page import PageResult
from framework.starter_cache.public import CacheHandler, cache
from framework.starter_database.public import (
    SessionProvider,
    transactional,
)
from framework.starter_di.public import (
    Inject,
    service,
)
from module_system.controller.admin.mail.vo.account.mail_account_page_req_vo import (
    MailAccountPageReqVO,
)
from module_system.controller.admin.mail.vo.account.mail_account_save_req_vo import (
    MailAccountSaveReqVO,
)
from module_system.dal.cache.mail.dto.mail_account_cache_dto import MailAccountCacheDTO
from module_system.dal.cache.system_cache_key_constants import SystemCacheKeyConstants
from module_system.dal.dataobject.mail.mail_account_do import MailAccountDO
from module_system.dal.mapper.mail.mail_account_mapper import MailAccountMapper
from module_system.dal.mapper.notification.notice_mapper import NoticeMapper
from module_system.definitions.constants.error_code_constants import ErrorCodeConstants
from module_system.service.mail.mail_account_service import MailAccountService
from module_system.service.mail.mail_template_service import MailTemplateService


@service(interface=MailAccountService)
class MailAccountServiceImpl(MailAccountService):
    cache_handler: CacheHandler = Inject()
    database: SessionProvider = Inject()
    "邮箱账号服务实现类"
    mail_account_mapper: MailAccountMapper = Inject()
    mail_template_service: MailTemplateService = Inject()
    notice_mapper: NoticeMapper = Inject()
    default_ttl: int = 3600

    @override
    @transactional
    async def create_mail_account(self, create_req_vo: MailAccountSaveReqVO) -> int:
        if create_req_vo.id is not None:
            raise IllegalArgumentException(
                msg="新增邮箱账号不能指定编号", message_key="system.mail_account.create_id"
            )
        account = MailAccountDO(
            **create_req_vo.to_write_dict(
                fields={
                    "id",
                    "mail",
                    "username",
                    "password",
                    "host",
                    "port",
                    "ssl_enable",
                    "starttls_enable",
                },
                exclude_unset=False,
            )
        )
        await self.mail_account_mapper.insert(account)
        return account.id

    @override
    @transactional
    async def update_mail_account(self, update_req_vo: MailAccountSaveReqVO) -> None:
        self.database.after_commit(
            lambda: self.cache_handler.delete_all(SystemCacheKeyConstants.MAIL_ACCOUNT),
            required=True,
            name="system-cache",
        )
        await self._validate_exists(update_req_vo.id)
        values = update_req_vo.to_write_dict(
            fields={
                "id",
                "mail",
                "username",
                "password",
                "host",
                "port",
                "ssl_enable",
                "starttls_enable",
            },
        )
        if update_req_vo.password is None:
            values.pop("password", None)
        update_obj = MailAccountDO(**values)
        await self.mail_account_mapper.update_by_id(update_obj)

    @override
    @transactional
    async def delete_mail_account(self, id: int) -> None:
        self.database.after_commit(
            lambda: self.cache_handler.delete_all(SystemCacheKeyConstants.MAIL_ACCOUNT),
            required=True,
            name="system-cache",
        )
        await self._validate_exists(id)
        await self._validate_not_referenced(id)
        await self.mail_account_mapper.delete_by_id(id)

    @override
    @transactional
    async def delete_mail_account_batch(self, ids: list[int]) -> int:
        unique_ids = list(dict.fromkeys(ids))
        if not unique_ids:
            raise IllegalArgumentException(
                msg="邮箱账号编号列表不能为空", message_key="system.mail_account.ids_required"
            )
        self.database.after_commit(
            lambda: self.cache_handler.delete_all(SystemCacheKeyConstants.MAIL_ACCOUNT),
            required=True,
            name="system-cache",
        )
        accounts = await self.mail_account_mapper.select_by_ids(unique_ids)
        if len(accounts) != len(unique_ids):
            raise ServiceException(ErrorCodeConstants.MAIL_ACCOUNT_NOT_EXISTS)
        for account_id in unique_ids:
            await self._validate_not_referenced(account_id)
        return await self.mail_account_mapper.delete_by_ids(unique_ids)

    @override
    async def get_mail_account(self, id: int) -> MailAccountDO | None:
        return await self.mail_account_mapper.select_by_id(id)

    @override
    @cache(
        SystemCacheKeyConstants.MAIL_ACCOUNT,
        key="id:{{id}}",
        ttl_seconds=default_ttl,
        unless=lambda result, *_, **__: result is None,
    )
    async def get_mail_account_from_cache(self, id: int) -> MailAccountCacheDTO | None:
        loaded = await self.get_mail_account(id)
        return None if loaded is None else MailAccountCacheDTO.model_validate(loaded)

    @override
    async def get_mail_account_page(
        self, page_req_vo: MailAccountPageReqVO
    ) -> PageResult[MailAccountDO]:
        return await self.mail_account_mapper.select_page(page_req_vo)

    @override
    async def get_mail_account_list(self) -> list[MailAccountDO]:
        return await self.mail_account_mapper.select_all()

    async def _validate_not_referenced(self, account_id: int) -> None:
        """校验邮箱账号未被邮件模板或系统通知引用。"""
        if await self.mail_template_service.get_mail_template_count_by_account_id(account_id) > 0:
            raise ServiceException(ErrorCodeConstants.MAIL_ACCOUNT_RELATE_TEMPLATE_EXISTS)
        if await self.notice_mapper.select_count_by_mail_account_id(account_id) > 0:
            raise ServiceException(
                GlobalErrorCodeConstants.CONFLICT,
                msg="该邮箱账号已被系统通知引用，无法删除",
                message_key="system.mail_account.in_use",
            )

    async def _validate_exists(self, id: int) -> MailAccountDO:
        """校验邮箱账号是否存在"""
        account = await self.mail_account_mapper.select_by_id(id)
        if account is None:
            raise ServiceException(ErrorCodeConstants.MAIL_ACCOUNT_NOT_EXISTS)
        return account
