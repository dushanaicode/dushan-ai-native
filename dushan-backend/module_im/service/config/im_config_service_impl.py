from typing import override

from pydantic import ValidationError

from framework.common.exception import ConfigurationException, ServiceException
from framework.starter_database.public import DatabaseSettings, SessionProvider, transactional
from framework.starter_di.public import Inject, post_construct_hook, service
from module_im.controller.admin.vo import ImConfigRespVO, ImConfigSaveReqVO
from module_im.dal.dataobject.im_config_do import ImConfigDO
from module_im.dal.mapper.im_config_mapper import ImConfigMapper
from module_im.definitions.constants.error_code_constants import ErrorCodeConstants
from module_im.definitions.constants.im_constants import ImConstants
from module_im.service.config.im_config_service import ImConfigService
from module_im.service.desk.dispatch import ServiceDispatch


@service(interface=ImConfigService)
class ImConfigServiceImpl(ImConfigService):
    configs: ImConfigMapper = Inject()
    dispatch: ServiceDispatch = Inject()
    settings: DatabaseSettings = Inject()

    @post_construct_hook
    async def validate_initial_config(self) -> None:
        # DI 初始化早于 DatabaseStep。只在校验期间打开独立的受管会话，随后释放。
        async with SessionProvider(self.settings).lifespan() as database:
            mapper = ImConfigMapper()
            mapper.session_provider = database
            self._validate(await mapper.get_config())

    @staticmethod
    def _validate(row: ImConfigDO | None) -> ImConfigRespVO:
        if row is None or type(row.dispatch_no) is not int or row.dispatch_no < 0:
            raise ConfigurationException(
                msg="IM 接待配置缺失或无效", message_key="im.config.invalid"
            )
        try:
            return ImConfigRespVO.model_validate(row)
        except ValidationError as error:
            raise ConfigurationException(
                msg="IM 接待配置缺失或无效", message_key="im.config.invalid"
            ) from error

    @override
    async def get_config(self) -> ImConfigRespVO:
        return self._validate(await self.configs.get_config())

    @override
    @transactional
    async def save_config(self, req: ImConfigSaveReqVO) -> None:
        current = self._validate(await self.configs.lock())
        if current.version != req.version:
            raise ServiceException(ErrorCodeConstants.CONFIG_CONFLICT)
        await self.configs.update_by_condition(
            {
                "assignment_mode": req.assignment_mode,
                "max_concurrent_per_agent": req.max_concurrent_per_agent,
                "version": current.version + 1,
            },
            ImConfigDO.id == ImConstants.CONFIG_ID,
        )
        self.dispatch.schedule(req.assignment_mode)
