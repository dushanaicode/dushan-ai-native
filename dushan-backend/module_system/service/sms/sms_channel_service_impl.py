from __future__ import annotations

from typing import override

from framework.common.enums import ApplicationEnvironmentEnum, StatusEnum
from framework.common.exception import IllegalArgumentException, ServiceException
from framework.common.page import PageResult
from framework.starter_database.public import (
    transactional,
)
from framework.starter_di.public import (
    Inject,
    service,
)
from module_system.config.system_settings import SystemSettings
from module_system.controller.admin.sms.vo.channel.sms_channel_page_req_vo import (
    SmsChannelPageReqVO,
)
from module_system.controller.admin.sms.vo.channel.sms_channel_save_req_vo import (
    SmsChannelSaveReqVO,
)
from module_system.dal.dataobject.sms.sms_channel_do import SmsChannelDO
from module_system.dal.mapper.sms.sms_channel_mapper import SmsChannelMapper
from module_system.dal.mapper.sms.sms_template_mapper import SmsTemplateMapper
from module_system.definitions.constants.error_code_constants import ErrorCodeConstants
from module_system.framework.sms.enums.sms_channel_enum import SmsChannelEnum
from module_system.framework.sms.sms_callback_token import SmsCallbackToken
from module_system.framework.sms.sms_debug_channel_policy import VERIFICATION_TEMPLATE_CODES
from module_system.service.sms.sms_channel_service import SmsChannelService


@service(interface=SmsChannelService)
class SmsChannelServiceImpl(SmsChannelService):
    settings: SystemSettings = Inject()
    sms_channel_mapper: SmsChannelMapper = Inject()
    sms_template_mapper: SmsTemplateMapper = Inject()
    environment: ApplicationEnvironmentEnum = Inject()

    async def get_callback_token(self, channel_id: int) -> str:
        channel = await self._validate_sms_channel_exists(channel_id)
        return SmsCallbackToken.create(self.settings.sms_callback_token, channel.id)

    @override
    @transactional
    async def create_sms_channel(self, create_req_vo: SmsChannelSaveReqVO) -> int:
        if create_req_vo.id is not None:
            raise IllegalArgumentException(
                msg="新增短信渠道不能指定编号", message_key="system.sms_channel.create_id"
            )
        if (
            SmsChannelEnum.is_debug_channel(create_req_vo.code)
            and self.environment is not ApplicationEnvironmentEnum.DEVELOPMENT
        ):
            raise IllegalArgumentException(
                msg="非开发环境禁止创建调试短信渠道", message_key="system.sms_channel.debug_create"
            )
        channel = SmsChannelDO(
            **create_req_vo.to_write_dict(
                fields={
                    "id",
                    "signature",
                    "code",
                    "status",
                    "remark",
                    "api_key",
                    "api_secret",
                    "callback_url",
                },
                exclude_unset=False,
            )
        )
        await self.sms_channel_mapper.insert(channel)
        return channel.id

    @override
    @transactional
    async def update_sms_channel(self, update_req_vo: SmsChannelSaveReqVO) -> None:
        channel = await self._validate_sms_channel_exists(update_req_vo.id)
        if channel.code != update_req_vo.code:
            raise ServiceException(ErrorCodeConstants.SMS_CHANNEL_CODE_IMMUTABLE)
        if (
            SmsChannelEnum.is_debug_channel(channel.code)
            and update_req_vo.status == StatusEnum.ENABLE.code
        ):
            await self._validate_debug_channel_enable(channel.id)
        values = update_req_vo.to_write_dict(
            fields={
                "id",
                "signature",
                "code",
                "status",
                "remark",
                "api_key",
                "api_secret",
                "callback_url",
            },
        )
        for field in ("api_key", "api_secret"):
            if field in values and values[field] is None:
                values.pop(field)
        update_obj = SmsChannelDO(**values)
        await self.sms_channel_mapper.update_by_id(update_obj)

    @override
    @transactional
    async def update_status(self, channel_id: int, status: int) -> None:
        """更新短信渠道状态"""
        channel = await self._validate_sms_channel_exists(channel_id)
        if SmsChannelEnum.is_debug_channel(channel.code) and status == StatusEnum.ENABLE.code:
            await self._validate_debug_channel_enable(channel.id)
        update_obj = SmsChannelDO(id=channel_id, status=status)
        await self.sms_channel_mapper.update_by_id(update_obj)

    @override
    @transactional
    async def delete_sms_channel(self, sms_channel_id: int) -> None:
        await self._validate_sms_channel_exists(sms_channel_id)
        count = await self.sms_template_mapper.select_count_by_channel_id(sms_channel_id)
        if count > 0:
            raise ServiceException(ErrorCodeConstants.SMS_CHANNEL_HAS_CHILDREN)
        await self.sms_channel_mapper.delete_by_id(sms_channel_id)

    @override
    @transactional
    async def delete_sms_channel_batch(self, ids: list[int]) -> int:
        for channel_id in ids:
            await self._validate_sms_channel_exists(channel_id)
            template_count = await self.sms_template_mapper.select_count_by_channel_id(channel_id)
            if template_count > 0:
                channel = await self.sms_channel_mapper.select_by_id(channel_id)
                raise ServiceException(
                    ErrorCodeConstants.SMS_CHANNEL_HAS_CHILDREN, channel.signature
                )
        return await self.sms_channel_mapper.delete_by_ids(ids)

    @override
    async def get_sms_channel(self, sms_channel_id: int) -> SmsChannelDO | None:
        return await self.sms_channel_mapper.select_by_id(sms_channel_id)

    @override
    async def get_sms_channel_list(self) -> list[SmsChannelDO]:
        return await self.sms_channel_mapper.select_list()

    @override
    async def get_sms_channel_page(
        self, page_req_vo: SmsChannelPageReqVO
    ) -> PageResult[SmsChannelDO]:
        return await self.sms_channel_mapper.select_page(page_req_vo)

    async def _validate_sms_channel_exists(self, sms_channel_id: int) -> SmsChannelDO:
        channel = await self.sms_channel_mapper.select_by_id(sms_channel_id)
        if channel is None:
            raise ServiceException(ErrorCodeConstants.SMS_CHANNEL_NOT_EXISTS)
        return channel

    async def _validate_debug_channel_enable(self, channel_id: int) -> None:
        """限制调试短信渠道仅可在开发环境启用，且不得绑定任何验证码模板。"""
        if self.environment is not ApplicationEnvironmentEnum.DEVELOPMENT:
            raise IllegalArgumentException(
                msg="非开发环境禁止启用调试短信渠道", message_key="system.sms_channel.debug_enable"
            )
        if await self.sms_template_mapper.exists_verification_template_by_channel_id(
            channel_id, VERIFICATION_TEMPLATE_CODES
        ):
            raise IllegalArgumentException(
                msg="调试短信渠道已绑定验证码模板，禁止启用",
                message_key="system.sms_channel.debug_template",
            )
