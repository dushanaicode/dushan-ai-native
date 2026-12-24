from __future__ import annotations

from typing import override

from pydantic import ValidationError

from framework.common.enums import StatusEnum
from framework.common.exception import (
    ConfigurationException,
    IllegalArgumentException,
    ServiceException,
)
from framework.common.page import PageResult
from framework.starter_database.public import (
    DatabaseErrorCodes,
    DatabaseException,
    DatabaseStarter,
    SessionProvider,
    transactional,
)
from framework.starter_di.public import (
    Inject,
    service,
)
from framework.starter_i18n.public import I18nTranslator
from framework.starter_web.public import RequestContext
from module_infra.controller.admin.data_source.vo.data_source_config_page_req_vo import (
    DataSourceConfigPageReqVO,
)
from module_infra.controller.admin.data_source.vo.data_source_config_save_req_vo import (
    DataSourceConfigSaveReqVO,
)
from module_infra.dal.dataobject.data_source.data_source_config_do import DataSourceConfigDO
from module_infra.dal.mapper.data_source.data_source_config_mapper import DataSourceConfigMapper
from module_infra.definitions.constants.error_code_constants import ErrorCodeConstants
from module_infra.service.data_source.data_source_config_service import DataSourceConfigService
from module_infra.util.data_source.data_source_utils import DataSourceUtils


@service(interface=DataSourceConfigService)
class DataSourceConfigServiceImpl(DataSourceConfigService):
    """数据源配置服务实现类"""

    data_source_config_mapper: DataSourceConfigMapper = Inject()
    database_starter: DatabaseStarter = Inject()
    data_source_utils: DataSourceUtils = Inject()
    translator: I18nTranslator = Inject()

    @override
    @transactional
    async def create_data_source_config(self, create_req_vo: DataSourceConfigSaveReqVO) -> int:
        """创建数据源配置"""
        if create_req_vo.is_default and create_req_vo.status != StatusEnum.ENABLE.code:
            raise IllegalArgumentException(
                msg="停用状态的数据源不能设为默认数据源",
                message_key="validation.infra.data_source.default_disabled",
            )
        await self._validate_data_source_config_name_unique(None, create_req_vo.name)
        if not create_req_vo.url:
            raise ServiceException(ErrorCodeConstants.DATA_SOURCE_CONFIG_URL_REQUIRED)
        self._validate_url_driver(create_req_vo.url)
        self._validate_db_type_and_url(create_req_vo.url, create_req_vo.db_type)
        data_source_config = DataSourceConfigDO(
            **create_req_vo.to_write_dict(
                fields={
                    "id",
                    "name",
                    "url",
                    "status",
                    "db_type",
                    "source_type",
                    "is_default",
                    "pool_size",
                    "max_overflow",
                    "pool_recycle",
                    "pool_timeout",
                    "echo",
                    "remark",
                },
                exclude_unset=False,
            )
        )
        await self._require_connection(data_source_config)
        if create_req_vo.is_default:
            await self._clear_default_data_sources(create_req_vo.source_type, keep_id=None)
        await self.data_source_config_mapper.insert(data_source_config)
        if data_source_config.status == StatusEnum.ENABLE.code:
            await self._reload_datasources()
        return data_source_config.id

    @override
    @transactional
    async def update_data_source_config(self, update_req_vo: DataSourceConfigSaveReqVO) -> None:
        """更新数据源配置"""
        # 切换默认源时先按主键顺序锁住同类型数据源，避免各自持有目标行再互等。
        locked_sources = None
        if update_req_vo.is_default:
            locked_sources = (
                await self.data_source_config_mapper.select_list_by_source_type_for_update(
                    update_req_vo.source_type
                )
            )
        original_config = await self._lock_data_source_config(update_req_vo.id)
        if update_req_vo.is_default and update_req_vo.status != StatusEnum.ENABLE.code:
            raise IllegalArgumentException(
                msg="停用状态的数据源不能设为默认数据源",
                message_key="validation.infra.data_source.default_disabled",
            )
        if update_req_vo.status != StatusEnum.ENABLE.code and original_config.is_default:
            raise IllegalArgumentException(
                msg="不能直接停用默认数据源，请先切换其他启用数据源为默认",
                message_key="infra.data_source.disable_default",
            )
        await self._validate_data_source_config_name_unique(update_req_vo.id, update_req_vo.name)
        effective_url = original_config.url if update_req_vo.url is None else update_req_vo.url
        self._validate_url_driver(effective_url)
        self._validate_db_type_and_url(effective_url, update_req_vo.db_type)
        fields = {
            "id",
            "name",
            "url",
            "status",
            "db_type",
            "source_type",
            "is_default",
            "pool_size",
            "max_overflow",
            "pool_recycle",
            "pool_timeout",
            "echo",
            "remark",
        }
        write_values = update_req_vo.to_write_dict(fields=fields)
        if update_req_vo.url is None:
            write_values.pop("url", None)
        url_changed = effective_url != original_config.url
        if url_changed or (
            update_req_vo.status == StatusEnum.ENABLE.code
            and original_config.status != StatusEnum.ENABLE.code
        ):
            probe_values = {
                field: getattr(original_config, field) for field in fields - write_values.keys()
            }
            await self._require_connection(DataSourceConfigDO(**(probe_values | write_values)))
        # 省略默认标记且类型不变时，只保留本行原值。默认源迁移类型仍需清除新类型的旧默认项。
        if update_req_vo.is_default or (
            original_config.source_type != update_req_vo.source_type
            and write_values.get("is_default", original_config.is_default)
        ):
            await self._clear_default_data_sources(
                update_req_vo.source_type, keep_id=update_req_vo.id, rows=locked_sources
            )
        await self.data_source_config_mapper.update_by_id(DataSourceConfigDO(**write_values))
        await self._reload_datasources()

    @override
    @transactional
    async def update_status(self, data_source_config_id: int, status: int) -> None:
        """更新数据源配置状态；禁止直接停用默认数据源，重新启用前复探连接。"""
        if isinstance(status, bool) or status not in {
            StatusEnum.ENABLE.code,
            StatusEnum.DISABLE.code,
        }:
            raise IllegalArgumentException(
                msg="数据源状态无效", message_key="infra.data_source.status_invalid"
            )
        original = await self._lock_data_source_config(data_source_config_id)
        if status != StatusEnum.ENABLE.code and original.is_default:
            raise IllegalArgumentException(
                msg="不能直接停用默认数据源，请先切换其他启用数据源为默认",
                message_key="infra.data_source.disable_default",
            )
        if status == StatusEnum.ENABLE.code and original.status != StatusEnum.ENABLE.code:
            self._validate_url_driver(original.url)
            self._validate_db_type_and_url(original.url, original.db_type)
            await self._require_connection(original)
        update_obj = DataSourceConfigDO(id=data_source_config_id, status=status)
        await self.data_source_config_mapper.update_by_id(update_obj)
        await self._reload_datasources()

    @override
    @transactional
    async def delete_data_source_config(self, id: int) -> None:
        """删除数据源配置"""
        data_source_config = await self._lock_data_source_config(id)
        if data_source_config.is_default:
            raise ServiceException(ErrorCodeConstants.DATA_SOURCE_CONFIG_DELETE_DEFAULT)
        await self.data_source_config_mapper.delete_by_id(id)
        if data_source_config.status == StatusEnum.ENABLE.code:
            await self._reload_datasources()

    @override
    async def get_data_source_config(self, id: int) -> DataSourceConfigDO | None:
        """获取数据源配置"""
        return await self.data_source_config_mapper.select_by_id(id)

    @override
    async def get_data_source_config_page(
        self, page_req_vo: DataSourceConfigPageReqVO
    ) -> PageResult[DataSourceConfigDO]:
        """获取数据源配置分页"""
        return await self.data_source_config_mapper.select_page(page_req_vo)

    @override
    async def get_data_source_config_list(self) -> list[DataSourceConfigDO]:
        """获取所有数据源配置列表"""
        return await self.data_source_config_mapper.select_list()

    @override
    async def get_data_source_config_list_by_status(self, status: int) -> list[DataSourceConfigDO]:
        """根据状态获取数据源配置列表"""
        return await self.data_source_config_mapper.select_list_by_status(status)

    @override
    async def test_data_source_config(self, id: int) -> tuple[bool, str]:
        """测试数据源配置连接"""
        accept_language = RequestContext.current().accept_language
        try:
            data_source_config = await self._validate_data_source_config_exists(id)
            await self._require_connection(data_source_config)
        except ServiceException as error:
            return False, self.translator.translate_any_scope(
                error.message_key,
                accept_language,
                default=error.msg,
                args=error.format_args,
            )
        return True, self.translator.translate_any_scope(
            "infra.data_source.test_success", accept_language, default="连接成功"
        )

    @staticmethod
    def _validate_url_driver(url: str) -> None:
        """校验数据源 URL 驱动白名单，拒绝非白名单或 sqlite 驱动。"""
        try:
            DataSourceUtils.validate_url(url)
        except ConfigurationException as error:
            raise ServiceException(
                ErrorCodeConstants.DATA_SOURCE_CONFIG_TEST_FAILED,
                msg="数据源连接测试失败：不支持的数据库驱动或连接 URL",
                message_key="infra.data_source.test_driver_unsupported",
            ) from error

    @staticmethod
    def _validate_db_type_and_url(url: str, db_type: str) -> None:
        """校验数据源类型合法且与连接 URL 驱动一致。"""
        try:
            DataSourceUtils.validate_url_for_db_type(url, db_type)
        except ConfigurationException as error:
            raise IllegalArgumentException(msg=error.msg, message_key=error.message_key) from error

    async def _require_connection(self, config: DataSourceConfigDO) -> None:
        """仅将已知连接与配置失败转换为业务错误，保留原因且不公开凭证。"""
        try:
            await self.data_source_utils.test_connection(config)
        except (ConfigurationException, ValidationError, DatabaseException, OSError) as error:
            if isinstance(error, DatabaseException) and error.error_code not in (
                DatabaseErrorCodes.ERROR,
                DatabaseErrorCodes.CONNECTION_FAILED,
                DatabaseErrorCodes.POOL_TIMEOUT,
                DatabaseErrorCodes.STATEMENT_TIMEOUT,
            ):
                raise
            if isinstance(error, (ConfigurationException, ValidationError)):
                raise ServiceException(
                    ErrorCodeConstants.DATA_SOURCE_CONFIG_TEST_FAILED,
                    msg="数据源连接测试失败：连接配置不正确",
                    message_key="infra.data_source.test_config_invalid",
                ) from error
            raise ServiceException(
                ErrorCodeConstants.DATA_SOURCE_CONFIG_TEST_FAILED,
                msg="数据源连接测试失败：无法连接数据库，请检查主机、端口、库名、账号和网络",
                message_key="infra.data_source.test_unreachable",
            ) from error

    @override
    async def get_default_data_source_config(self, source_type: int) -> DataSourceConfigDO | None:
        """获取默认数据源配置"""
        return await self.data_source_config_mapper.select_default_datasource(source_type)

    async def _validate_data_source_config_exists(self, id: int) -> DataSourceConfigDO:
        """校验数据源配置是否存在"""
        data_source_config = await self.data_source_config_mapper.select_by_id(id)
        if not data_source_config:
            raise ServiceException(ErrorCodeConstants.DATA_SOURCE_CONFIG_DATA_NOT_EXISTS)
        return data_source_config

    async def _lock_data_source_config(self, id: int) -> DataSourceConfigDO:
        """在行锁下校验数据源配置是否存在。"""
        data_source_config = await self.data_source_config_mapper.select_by_id_for_update(id)
        if not data_source_config:
            raise ServiceException(ErrorCodeConstants.DATA_SOURCE_CONFIG_DATA_NOT_EXISTS)
        return data_source_config

    async def _validate_data_source_config_name_unique(self, id: int | None, name: str) -> None:
        """校验数据源名称是否唯一"""
        data_source_config = await self.data_source_config_mapper.select_by_name(name)
        if data_source_config is None:
            return
        if id is not None and data_source_config.id == id:
            return
        raise ServiceException(ErrorCodeConstants.DATA_SOURCE_CONFIG_NAME_DUPLICATE, name)

    async def _clear_default_data_sources(
        self, source_type: int, *, keep_id: int | None, rows: list[DataSourceConfigDO] | None = None
    ) -> None:
        """在主库行锁下清除同类型其余默认数据源标记（包含停用历史行），保证原子切换。"""
        if rows is None:
            rows = await self.data_source_config_mapper.select_list_by_source_type_for_update(
                source_type
            )
        for row in rows:
            if row.is_default and row.id != keep_id:
                row.is_default = False
                await self.data_source_config_mapper.update_by_id(row)

    async def _reload_datasources(self):
        if self.database.settings.dynamic_enabled:
            self.database.after_commit(
                self.database_starter.refresh_sources, name="infra-data-source-refresh"
            )

    database: SessionProvider = Inject()
