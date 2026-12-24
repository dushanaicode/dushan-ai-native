from typing import override

from framework.common.enums import StatusEnum
from framework.common.exception import IllegalArgumentException, ServiceException
from framework.starter_database.public import (
    DatabaseErrorCodes,
    DatabaseException,
    transactional,
)
from framework.starter_di.public import Inject, service
from module_member.controller.admin.signin.vo.config.member_sign_in_config_save_req_vo import (
    MemberSignInConfigSaveReqVO,
)
from module_member.dal.dataobject.signin.member_sign_in_config_do import MemberSignInConfigDO
from module_member.dal.mapper.signin.member_sign_in_config_mapper import MemberSignInConfigMapper
from module_member.definitions.constants.error_code_constants import ErrorCodeConstants
from module_member.service.signin.member_sign_in_config_service import MemberSignInConfigService


@service(interface=MemberSignInConfigService)
class MemberSignInConfigServiceImpl(MemberSignInConfigService):
    """会员签到规则配置服务实现。"""

    WRITE_FIELDS = frozenset({"day", "point", "experience", "status"})

    member_sign_in_config_mapper: MemberSignInConfigMapper = Inject()

    @override
    async def create_sign_in_config(self, create_req_vo: MemberSignInConfigSaveReqVO) -> int:
        """校验签到天数唯一后新增规则，并发唯一键冲突映射为 SIGN_IN_CONFIG_EXISTS。"""
        try:
            return await self._create_sign_in_config_tx(create_req_vo)
        except DatabaseException as error:
            if error.error_code is DatabaseErrorCodes.UNIQUE_VIOLATION:
                existing = await self.member_sign_in_config_mapper.select_by_day(create_req_vo.day)
                if existing is not None:
                    raise ServiceException(ErrorCodeConstants.SIGN_IN_CONFIG_EXISTS) from error
            raise

    @transactional
    async def _create_sign_in_config_tx(self, create_req_vo: MemberSignInConfigSaveReqVO) -> int:
        await self._validate_day_unique(create_req_vo.day, None)
        config = MemberSignInConfigDO(
            **create_req_vo.to_write_dict(fields=self.WRITE_FIELDS, exclude_unset=False)
        )
        await self.member_sign_in_config_mapper.insert(config)
        return config.id

    @override
    async def update_sign_in_config(self, update_req_vo: MemberSignInConfigSaveReqVO) -> None:
        """锁定规则并校验签到天数不冲突后更新规则。"""
        if update_req_vo.id is None:
            raise ServiceException(ErrorCodeConstants.SIGN_IN_CONFIG_NOT_EXISTS)
        config_id = update_req_vo.id
        try:
            await self._update_sign_in_config_tx(config_id, update_req_vo)
        except DatabaseException as error:
            if error.error_code is DatabaseErrorCodes.UNIQUE_VIOLATION:
                existing = await self.member_sign_in_config_mapper.select_by_day(update_req_vo.day)
                if existing is not None and existing.id != config_id:
                    raise ServiceException(ErrorCodeConstants.SIGN_IN_CONFIG_EXISTS) from error
            raise

    @transactional
    async def _update_sign_in_config_tx(
        self, config_id: int, update_req_vo: MemberSignInConfigSaveReqVO
    ) -> None:
        await self._lock_exists(config_id)
        await self._validate_day_unique(update_req_vo.day, config_id)
        values = update_req_vo.to_write_dict(fields=self.WRITE_FIELDS)
        await self.member_sign_in_config_mapper.update_by_id(
            MemberSignInConfigDO(id=config_id, **values)
        )

    @override
    @transactional
    async def update_sign_in_config_status(self, config_id: int, status: int) -> None:
        """锁定签到规则并仅更新其启用状态。"""
        if isinstance(config_id, bool) or not isinstance(config_id, int) or config_id <= 0:
            raise IllegalArgumentException(msg="签到规则编号必须为正整数")
        if isinstance(status, bool) or not isinstance(status, int):
            raise IllegalArgumentException(msg="签到规则状态必须为整数")
        if StatusEnum.get_by_code(status) is None:
            raise IllegalArgumentException(msg="签到规则状态不在允许范围内")
        config = await self._lock_exists(config_id)
        if config.status == status:
            return
        await self.member_sign_in_config_mapper.update_by_id(
            MemberSignInConfigDO(id=config_id, status=status)
        )

    @override
    @transactional
    async def delete_sign_in_config(self, config_id: int) -> None:
        """锁定并校验存在后软删除签到规则。"""
        await self._lock_exists(config_id)
        await self.member_sign_in_config_mapper.delete_by_id(config_id)

    @override
    async def get_sign_in_config(self, config_id: int) -> MemberSignInConfigDO | None:
        """按编号查询签到规则。"""
        return await self.member_sign_in_config_mapper.select_by_id(config_id)

    @override
    async def get_sign_in_config_list(
        self, status: int | None = None
    ) -> list[MemberSignInConfigDO]:
        """按可选状态查询签到规则列表，结果按天数升序排列。"""
        if status is None:
            configs = await self.member_sign_in_config_mapper.select_list()
            configs.sort(key=lambda item: (item.day, item.id))
            return configs
        return await self.member_sign_in_config_mapper.select_list_by_status(status)

    async def _lock_exists(self, config_id: int) -> MemberSignInConfigDO:
        config = await self.member_sign_in_config_mapper.select_by_id_for_update(config_id)
        if config is None:
            raise ServiceException(ErrorCodeConstants.SIGN_IN_CONFIG_NOT_EXISTS)
        return config

    async def _validate_day_unique(self, day: int, config_id: int | None) -> None:
        existing = await self.member_sign_in_config_mapper.select_by_day(day)
        if existing is not None and (config_id is None or existing.id != config_id):
            raise ServiceException(ErrorCodeConstants.SIGN_IN_CONFIG_EXISTS)
