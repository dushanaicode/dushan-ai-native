from typing import override

from framework.common.enums import StatusEnum
from framework.common.exception import ServiceException
from framework.common.page import PageResult
from framework.starter_ai.public import AiErrorCodes, AiException, AiRuntime, AiSettings
from framework.starter_database.public import DatabaseErrorCodes, DatabaseException, SessionProvider
from framework.starter_di.public import Inject, service
from framework.starter_security.public import (
    LogRecordContext,
    LogRecordSpec,
    SecuritySettings,
    log_record,
)
from framework.starter_web.public import RequestContext
from module_ai.controller.admin.provider.vo.protocol_resp_vo import ProtocolRespVO
from module_ai.controller.admin.provider.vo.provider_create_req_vo import ProviderCreateReqVO
from module_ai.controller.admin.provider.vo.provider_page_req_vo import ProviderPageReqVO
from module_ai.controller.admin.provider.vo.provider_resp_vo import ProviderRespVO
from module_ai.controller.admin.provider.vo.provider_rotate_req_vo import ProviderRotateReqVO
from module_ai.controller.admin.provider.vo.provider_update_req_vo import ProviderUpdateReqVO
from module_ai.controller.admin.provider.vo.version_status_req_vo import VersionStatusReqVO
from module_ai.dal.dataobject.provider.ai_provider_do import AiProviderDO
from module_ai.dal.mapper.provider.ai_provider_mapper import AiProviderMapper
from module_ai.definitions.constants.error_code_constants import ErrorCodeConstants as Errors
from module_ai.service.provider.provider_service import ProviderService
from module_ai.util.provider.credential_utils import CredentialUtils


@service(interface=ProviderService)
class ProviderServiceImpl(ProviderService):
    database: SessionProvider = Inject()
    settings: AiSettings = Inject()
    security_settings: SecuritySettings = Inject()
    log_context: LogRecordContext = Inject()
    providers: AiProviderMapper = Inject()

    @staticmethod
    def _runtime() -> AiRuntime:
        runtime = RequestContext.current().connection.app.state.ai
        if runtime is None or not runtime.is_ready:
            raise AiException(AiErrorCodes.ENGINE_UNAVAILABLE)
        return runtime

    @override
    async def protocol_list(self) -> list[ProtocolRespVO]:
        return [
            ProtocolRespVO(code=key, name=label) for key, label in self._runtime().protocols.items()
        ]

    @override
    async def validate_address(self, protocol: str, base_url: str) -> str:
        runtime = self._runtime()
        if protocol not in runtime.protocols or len(protocol) > 32:
            raise AiException(AiErrorCodes.PROTOCOL_UNAVAILABLE)
        address = await runtime.validate_base_url(base_url)
        if len(address) > 255:
            raise AiException(AiErrorCodes.DESTINATION_DENIED)
        return address

    @override
    async def page(self, req: ProviderPageReqVO) -> PageResult[ProviderRespVO]:
        rows = await self.providers.page(req)
        return rows.map(self._response)

    @staticmethod
    def _response(row: AiProviderDO) -> ProviderRespVO:
        return ProviderRespVO(
            id=row.id,
            code=row.code,
            name=row.name,
            protocol=row.protocol,
            base_url=row.base_url,
            status=row.status,
            version=row.version,
            has_key=bool(row.key_cipher and row.key_kid),
        )

    @override
    @log_record(
        LogRecordSpec(
            type="AI 供应商",
            sub_type="新增",
            success="供应商已新增",
            biz_no="{{ identifier }}",
            capture=(),
        )
    )
    async def create(self, req: ProviderCreateReqVO) -> int:
        address = await self.validate_address(req.protocol, req.base_url)
        identifier = self.database.next_id()
        if self.security_settings.bizlog_enabled:
            self.log_context.put("identifier", identifier)
        kid, cipher = CredentialUtils.encrypt(
            self.settings, identifier, req.protocol, address, req.api_key
        )
        row = AiProviderDO(
            id=identifier,
            code=req.code,
            name=req.name,
            protocol=req.protocol,
            base_url=address,
            key_kid=kid,
            key_cipher=cipher,
        )
        try:
            await self.providers.insert(row)
        except DatabaseException as exc:
            if exc.error_code != DatabaseErrorCodes.UNIQUE_VIOLATION:
                raise
            raise ServiceException(Errors.PROVIDER_CODE_EXISTS) from None
        return identifier

    async def _current(self, identifier: int, version: int) -> AiProviderDO:
        if self.security_settings.bizlog_enabled:
            self.log_context.put("identifier", identifier)
        row = await self.providers.find_current(identifier)
        if row is None:
            raise ServiceException(Errors.PROVIDER_NOT_EXISTS)
        if row.version != version or version == 2147483647:
            raise ServiceException(Errors.VERSION_CONFLICT)
        return row

    async def _change(self, row: AiProviderDO, values: dict[str, object]) -> None:
        changed = await self.providers.update_by_condition(
            {**values, "version": row.version + 1},
            AiProviderDO.id == row.id,
            AiProviderDO.version == row.version,
        )
        if changed != 1:
            raise ServiceException(Errors.VERSION_CONFLICT)

    @override
    @log_record(
        LogRecordSpec(
            type="AI 供应商",
            sub_type="编辑",
            success="供应商已编辑",
            biz_no="{{ identifier }}",
            capture=(),
        )
    )
    async def update(self, req: ProviderUpdateReqVO) -> None:
        row = await self._current(req.id, req.version)
        await self._change(row, {"name": req.name})

    @override
    @log_record(
        LogRecordSpec(
            type="AI 供应商",
            sub_type="启停",
            success="已更新供应商启用状态",
            biz_no="{{ identifier }}",
            capture=(),
        )
    )
    async def update_status(self, req: VersionStatusReqVO) -> None:
        row = await self._current(req.id, req.version)
        if req.status == StatusEnum.ENABLE.code:
            address = await self.validate_address(row.protocol, row.base_url)
            keys = self.settings.master_keys
            if (
                address != row.base_url
                or not row.key_cipher
                or keys is None
                or row.key_kid not in keys
            ):
                raise ServiceException(Errors.CREDENTIAL_UNAVAILABLE)
        await self._change(row, {"status": req.status})

    @override
    @log_record(
        LogRecordSpec(
            type="AI 供应商",
            sub_type="更换地址与密钥",
            success="供应商已更换地址与密钥",
            biz_no="{{ identifier }}",
            capture=(),
        )
    )
    async def rotate_key(self, req: ProviderRotateReqVO) -> None:
        row = await self._current(req.id, req.version)
        address = await self.validate_address(row.protocol, req.base_url)
        kid, cipher = CredentialUtils.encrypt(
            self.settings, row.id, row.protocol, address, req.api_key
        )
        await self._change(row, {"base_url": address, "key_kid": kid, "key_cipher": cipher})
