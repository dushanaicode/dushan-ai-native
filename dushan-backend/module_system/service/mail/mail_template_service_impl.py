from __future__ import annotations

import string
from typing import override

from framework.common.exception import IllegalArgumentException, ServiceException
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
from module_system.controller.admin.mail.vo.template.mail_template_page_req_vo import (
    MailTemplatePageReqVO,
)
from module_system.controller.admin.mail.vo.template.mail_template_save_req_vo import (
    MailTemplateSaveReqVO,
)
from module_system.dal.cache.mail.dto.mail_template_cache_dto import MailTemplateCacheDTO
from module_system.dal.cache.system_cache_key_constants import SystemCacheKeyConstants
from module_system.dal.dataobject.mail.mail_template_do import MailTemplateDO
from module_system.dal.mapper.mail.mail_account_mapper import MailAccountMapper
from module_system.dal.mapper.mail.mail_template_mapper import MailTemplateMapper
from module_system.definitions.constants.error_code_constants import ErrorCodeConstants
from module_system.service.mail.mail_template_service import MailTemplateService
from module_system.service.security.rich_text_policy_service import RichTextPolicyService


@service(interface=MailTemplateService)
class MailTemplateServiceImpl(MailTemplateService):
    """邮件模板服务。"""

    @override
    async def get_mail_template_by_code(self, code: str) -> MailTemplateDO | None:
        """发送校验读取当前事务内的数据，不使用缓存回源子任务。"""
        return await self.mail_template_mapper.select_by_code(code)

    cache_handler: CacheHandler = Inject()
    database: SessionProvider = Inject()
    mail_template_mapper: MailTemplateMapper = Inject()
    mail_account_mapper: MailAccountMapper = Inject()
    rich_text_policy: RichTextPolicyService = Inject()
    default_ttl: int = 3600

    @override
    @transactional
    async def create_mail_template(self, create_req_vo: MailTemplateSaveReqVO) -> int:
        await self._validate_account_exists(create_req_vo.account_id)
        await self._validate_code_unique(None, create_req_vo.code)
        template = MailTemplateDO(
            **create_req_vo.to_write_dict(
                fields={
                    "id",
                    "name",
                    "code",
                    "account_id",
                    "nickname",
                    "title",
                    "content",
                    "params",
                    "status",
                    "remark",
                },
                exclude_unset=False,
            )
        )
        template.content = self.rich_text_policy.sanitize(template.content)
        template.params = self._extract_format_params(template.title, template.content)
        await self.mail_template_mapper.insert(template)
        return template.id

    @override
    @transactional
    async def update_mail_template(self, update_req_vo: MailTemplateSaveReqVO) -> None:
        self.database.after_commit(
            lambda: self.cache_handler.delete_all(SystemCacheKeyConstants.MAIL_TEMPLATE),
            required=True,
            name="system-cache",
        )
        await self._validate_exists(update_req_vo.id)
        await self._validate_account_exists(update_req_vo.account_id)
        await self._validate_code_unique(update_req_vo.id, update_req_vo.code)
        update_obj = MailTemplateDO(
            **update_req_vo.to_write_dict(
                fields={
                    "id",
                    "name",
                    "code",
                    "account_id",
                    "nickname",
                    "title",
                    "content",
                    "params",
                    "status",
                    "remark",
                },
            )
        )
        update_obj.content = self.rich_text_policy.sanitize(update_obj.content)
        update_obj.params = self._extract_format_params(update_obj.title, update_obj.content)
        await self.mail_template_mapper.update_by_id(update_obj)

    @override
    @transactional
    async def update_status(self, template_id: int, status: int) -> None:
        """更新邮件模板状态"""
        self.database.after_commit(
            lambda: self.cache_handler.delete_all(SystemCacheKeyConstants.MAIL_TEMPLATE),
            required=True,
            name="system-cache",
        )
        await self._validate_exists(template_id)
        update_obj = MailTemplateDO(id=template_id, status=status)
        await self.mail_template_mapper.update_by_id(update_obj)

    @override
    @transactional
    async def delete_mail_template(self, template_id: int) -> None:
        self.database.after_commit(
            lambda: self.cache_handler.delete_all(SystemCacheKeyConstants.MAIL_TEMPLATE),
            required=True,
            name="system-cache",
        )
        await self._validate_exists(template_id)
        await self.mail_template_mapper.delete_by_id(template_id)

    @override
    @transactional
    async def delete_mail_template_batch(self, ids: list[int]) -> int:
        unique_ids = list(dict.fromkeys(ids))
        if not unique_ids:
            raise IllegalArgumentException(
                msg="邮件模板编号列表不能为空", message_key="system.mail_template.ids_required"
            )
        self.database.after_commit(
            lambda: self.cache_handler.delete_all(SystemCacheKeyConstants.MAIL_TEMPLATE),
            required=True,
            name="system-cache",
        )
        templates = await self.mail_template_mapper.select_by_ids(unique_ids)
        if len(templates) != len(unique_ids):
            raise ServiceException(ErrorCodeConstants.MAIL_TEMPLATE_NOT_EXISTS)
        return await self.mail_template_mapper.delete_by_ids(unique_ids)

    @override
    async def get_mail_template(self, id: int) -> MailTemplateDO:
        return await self.mail_template_mapper.select_by_id(id)

    @override
    @cache(
        SystemCacheKeyConstants.MAIL_TEMPLATE,
        key="code:{{code}}",
        ttl_seconds=default_ttl,
        unless=lambda result, *_, **__: result is None,
    )
    async def get_mail_template_by_code_from_cache(self, code: str) -> MailTemplateCacheDTO | None:
        loaded = await self.mail_template_mapper.select_by_code(code)
        return None if loaded is None else MailTemplateCacheDTO.model_validate(loaded)

    @override
    async def get_mail_template_page(
        self, req_vo: MailTemplatePageReqVO
    ) -> PageResult[MailTemplateDO]:
        return await self.mail_template_mapper.select_page(req_vo)

    @override
    async def get_mail_template_list(self) -> list[MailTemplateDO]:
        return await self.mail_template_mapper.select_list()

    @override
    def format_mail_template_content(self, content: str, params: dict) -> str:
        return content.format_map(params)

    @override
    def parse_template_content_params(self, content: str) -> list[str]:
        return self._extract_format_params(content)

    @staticmethod
    def _extract_format_params(*texts: str) -> list[str]:
        """使用标准格式化语法解析并校验占位符，保序去重返回合法标识符参数名。"""
        formatter = string.Formatter()
        params: list[str] = []
        seen: set[str] = set()
        for text in texts:
            try:
                parsed = list(formatter.parse(text))
            except ValueError as error:
                raise IllegalArgumentException(
                    msg="邮件模板占位符语法无效",
                    message_key="system.mail_template.placeholder_syntax",
                ) from error
            for _, field_name, format_spec, conversion in parsed:
                if field_name is None:
                    continue
                if conversion is not None or format_spec:
                    raise IllegalArgumentException(
                        msg="邮件模板占位符不支持格式化说明或转换：{{{}}}",
                        message_key="system.mail_template.placeholder_format",
                        format_args=(field_name,),
                    )
                if not field_name or not field_name.isidentifier():
                    raise IllegalArgumentException(
                        msg="邮件模板占位符名称非法：{{{}}}",
                        message_key="system.mail_template.placeholder_name",
                        format_args=(field_name,),
                    )
                if field_name not in seen:
                    seen.add(field_name)
                    params.append(field_name)
        return params

    async def _validate_account_exists(self, account_id: int) -> None:
        """校验模板绑定的发件邮箱账号存在。"""
        account = await self.mail_account_mapper.select_by_id(account_id)
        if account is None:
            raise ServiceException(ErrorCodeConstants.MAIL_ACCOUNT_NOT_EXISTS)

    @override
    async def get_mail_template_count_by_account_id(self, account_id: int) -> int:
        return await self.mail_template_mapper.select_count_by_account_id(account_id)

    async def _validate_code_unique(self, id: int | None, code: str) -> None:
        """校验模板 code 是否唯一"""
        template = await self.mail_template_mapper.select_by_code(code)
        if template is None:
            return
        if id is None or id != template.id:
            raise ServiceException(ErrorCodeConstants.MAIL_TEMPLATE_CODE_EXISTS)

    async def _validate_exists(self, id: int) -> MailTemplateDO:
        """校验邮件模板是否存在"""
        template = await self.mail_template_mapper.select_by_id(id)
        if template is None:
            raise ServiceException(ErrorCodeConstants.MAIL_TEMPLATE_NOT_EXISTS)
        return template
