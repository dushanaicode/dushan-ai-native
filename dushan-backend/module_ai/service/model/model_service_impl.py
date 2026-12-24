from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from hashlib import sha256
from typing import override

from pydantic_core import PydanticCustomError

from framework.common.contracts import SnowflakeId
from framework.common.enums import StatusEnum
from framework.common.exception import ServiceException
from framework.common.page import PageResult
from framework.starter_ai.public import AiSettings, Limits, ModelTarget, Turn
from framework.starter_database.public import DatabaseErrorCodes, DatabaseException, SessionProvider
from framework.starter_di.public import Inject, service
from framework.starter_security.public import (
    LogRecordContext,
    LogRecordSpec,
    SecurityContext,
    SecurityRealm,
    SecuritySettings,
    log_record,
)
from module_ai.controller.admin.model.vo.model_create_req_vo import ModelCreateReqVO
from module_ai.controller.admin.model.vo.model_page_req_vo import ModelPageReqVO
from module_ai.controller.admin.model.vo.model_resp_vo import ModelRespVO
from module_ai.controller.admin.model.vo.model_update_req_vo import ModelUpdateReqVO
from module_ai.controller.admin.provider.vo.version_status_req_vo import VersionStatusReqVO
from module_ai.dal.dataobject.chat.ai_conversation_do import AiConversationDO
from module_ai.dal.dataobject.chat.ai_message_do import AiMessageDO
from module_ai.dal.dataobject.model.ai_model_do import AiModelDO
from module_ai.dal.dataobject.provider.ai_provider_do import AiProviderDO
from module_ai.dal.mapper.chat.ai_conversation_mapper import AiConversationMapper
from module_ai.dal.mapper.chat.ai_message_mapper import AiMessageMapper
from module_ai.dal.mapper.model.ai_model_mapper import AiModelMapper
from module_ai.dal.mapper.provider.ai_provider_mapper import AiProviderMapper
from module_ai.definitions.constants.error_code_constants import ErrorCodeConstants as Errors
from module_ai.definitions.enums.ai_turn_state_enum import AiTurnStateEnum
from module_ai.service.model.model_service import ModelService
from module_ai.service.provider.provider_service import ProviderService
from module_ai.util.provider.credential_utils import CredentialUtils
from module_ai.util.runtime.limits_utils import LimitsUtils
from module_infra.api.config.config_api import ConfigApi


@service(interface=ModelService)
class ModelServiceImpl(ModelService):
    database: SessionProvider = Inject()
    settings: AiSettings = Inject()
    security_settings: SecuritySettings = Inject()
    log_context: LogRecordContext = Inject()
    providers: AiProviderMapper = Inject()
    models: AiModelMapper = Inject()
    conversations: AiConversationMapper = Inject()
    messages: AiMessageMapper = Inject()
    security: SecurityContext = Inject()
    config: ConfigApi = Inject()
    provider_service: ProviderService = Inject()

    @override
    async def page(self, req: ModelPageReqVO) -> PageResult[ModelRespVO]:
        return (await self.models.page(req)).convert(ModelRespVO)

    @override
    @log_record(
        LogRecordSpec(
            type="AI 模型",
            sub_type="新增",
            success="模型已新增",
            biz_no="{{ identifier }}",
            capture=(),
        )
    )
    async def create(self, req: ModelCreateReqVO) -> int:
        remote_hash = sha256(req.remote_name.encode()).hexdigest()
        try:
            async with self.database.transaction():
                if await self.providers.select_by_id(req.provider_id) is None:
                    raise ServiceException(Errors.PROVIDER_NOT_EXISTS)
                existing = await self.models.find_remote(req.provider_id, remote_hash)
                if existing is not None:
                    if existing.remote_name != req.remote_name:
                        raise ServiceException(Errors.CONFIG_INVALID)
                    raise ServiceException(Errors.MODEL_EXISTS)
                values = req.to_write_dict(
                    fields={"provider_id", "remote_name", "name", "context_tokens", "output_tokens"}
                )
                item = await self.models.insert(AiModelDO(remote_hash=remote_hash, **values))
                if self.security_settings.bizlog_enabled:
                    self.log_context.put("identifier", item.id)
                return item.id
        except DatabaseException as exc:
            if exc.error_code != DatabaseErrorCodes.UNIQUE_VIOLATION:
                raise
            raise ServiceException(Errors.MODEL_EXISTS) from None

    async def _model(self, identifier: int) -> AiModelDO:
        row = await self.models.select_by_id(identifier)
        if row is None:
            raise ServiceException(Errors.MODEL_NOT_EXISTS)
        return row

    async def _enabled_provider(self, provider_id: int) -> AiProviderDO:
        provider = await self.providers.select_by_id(provider_id)
        if provider is None:
            raise ServiceException(Errors.PROVIDER_NOT_EXISTS)
        if provider.status != StatusEnum.ENABLE.code:
            raise ServiceException(Errors.PROVIDER_DISABLED)
        return provider

    async def _change(self, identifier: int, version: int, values: dict[str, object]) -> None:
        if self.security_settings.bizlog_enabled:
            self.log_context.put("identifier", identifier)
        async with self.database.transaction():
            row = await self._model(identifier)
            if version != row.version or version == 2147483647:
                raise ServiceException(Errors.VERSION_CONFLICT)
            if "status" in values and values["status"] == StatusEnum.ENABLE.code:
                await self._enabled_provider(row.provider_id)
            changed = await self.models.update_by_condition(
                {**values, "version": version + 1},
                AiModelDO.id == identifier,
                AiModelDO.version == version,
            )
            if changed != 1:
                raise ServiceException(Errors.VERSION_CONFLICT)

    @override
    @log_record(
        LogRecordSpec(
            type="AI 模型",
            sub_type="编辑",
            success="模型已编辑",
            biz_no="{{ identifier }}",
            capture=(),
        )
    )
    async def update(self, req: ModelUpdateReqVO) -> None:
        await self._change(
            req.id,
            req.version,
            req.to_write_dict(fields={"name", "context_tokens", "output_tokens"}),
        )

    @override
    @log_record(
        LogRecordSpec(
            type="AI 模型",
            sub_type="启停",
            success="已更新模型启用状态",
            biz_no="{{ identifier }}",
            capture=(),
        )
    )
    async def update_status(self, req: VersionStatusReqVO) -> None:
        await self._change(req.id, req.version, {"status": req.status})

    @override
    async def load_limits(self) -> Limits:
        """分类与数据从同一主库事务读取，不缓存成功结果。"""
        async with self.database.transaction():
            values = await self.config.get_values_by_type("framework", "ai_runtime")
            return LimitsUtils.parse(values)

    async def _check_turn(self, turn: Turn) -> None:
        session = self.security.require()
        if session.realm is not SecurityRealm.ACCOUNT or session.domain != "admin":
            raise ServiceException(Errors.SESSION_CHANGED)
        try:
            user_id = SnowflakeId.parse_input(session.account_id)
        except PydanticCustomError:
            raise ServiceException(Errors.SESSION_CHANGED) from None
        conversation = AiConversationDO
        if not await self.conversations.count(
            conversation.id == turn.conversation_id,
            conversation.user_id == user_id,
            conversation.model_id == turn.model_id,
            conversation.current_request_id == turn.request_id,
        ):
            raise ServiceException(Errors.CONVERSATION_NOT_EXISTS)
        message = AiMessageDO
        if not await self.messages.count(
            message.id == turn.message_id,
            message.user_id == user_id,
            message.conversation_id == turn.conversation_id,
            message.request_id == turn.request_id,
            message.role == "assistant",
            message.state == AiTurnStateEnum.RUNNING.code,
        ):
            raise ServiceException(Errors.TURN_NOT_EXISTS)

    @override
    @asynccontextmanager
    async def open_model(self, turn: Turn) -> AsyncIterator[ModelTarget]:
        """重验本轮归属和最新配置，退出数据库事务后再解析地址和使用凭据。"""
        async with self.database.transaction():
            limits = await self.load_limits()
            if not limits.enabled or not turn.limits.enabled:
                raise ServiceException(Errors.AI_DISABLED)
            await self._check_turn(turn)
            model = await self._model(turn.model_id)
            if model.provider_id != turn.provider_id:
                raise ServiceException(Errors.MODEL_NOT_EXISTS)
            if model.status != StatusEnum.ENABLE.code:
                raise ServiceException(Errors.MODEL_DISABLED)
            provider = await self._enabled_provider(model.provider_id)

        address = await self.provider_service.validate_address(provider.protocol, provider.base_url)
        if address != provider.base_url:
            raise ServiceException(Errors.CREDENTIAL_UNAVAILABLE)
        yield ModelTarget(
            protocol=provider.protocol,
            base_url=address,
            remote_name=model.remote_name,
            context_tokens=model.context_tokens,
            output_tokens=min(
                model.output_tokens, limits.max_output_tokens, turn.limits.max_output_tokens
            ),
            credential=CredentialUtils.decrypt(self.settings, provider),
        )
