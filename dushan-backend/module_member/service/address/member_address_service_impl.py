from __future__ import annotations

from typing import override

from framework.common.exception import GlobalErrorCodeConstants, ServiceException
from framework.starter_database.public import transactional
from framework.starter_di.public import Inject, service
from module_member.controller.app.address.vo.app_address_create_req_vo import (
    AppAddressCreateReqVO,
)
from module_member.controller.app.address.vo.app_address_update_req_vo import (
    AppAddressUpdateReqVO,
)
from module_member.dal.dataobject.address.member_address_do import MemberAddressDO
from module_member.dal.mapper.address.member_address_mapper import MemberAddressMapper
from module_member.dal.mapper.user.member_user_mapper import MemberUserMapper
from module_member.definitions.constants.error_code_constants import ErrorCodeConstants
from module_member.service.address.member_address_service import MemberAddressService


@service(interface=MemberAddressService)
class MemberAddressServiceImpl(MemberAddressService):
    """会员收件地址业务服务实现。"""

    WRITE_FIELDS = frozenset({"name", "mobile", "area_id", "detail_address", "default_status"})

    member_address_mapper: MemberAddressMapper = Inject()
    member_user_mapper: MemberUserMapper = Inject()

    @override
    @transactional
    async def create_address(self, user_id: int, create_req_vo: AppAddressCreateReqVO) -> int:
        """同一会员锁内串行切换默认地址，写入新地址并断言默认唯一。"""
        if create_req_vo.default_status is True:
            await self._lock_user_exists(user_id)
            await self.member_address_mapper.clear_default_by_user_id(user_id)
        values = create_req_vo.to_write_dict(fields=self.WRITE_FIELDS, exclude_unset=False)
        address = MemberAddressDO(user_id=user_id, **values)
        await self.member_address_mapper.insert(address)
        if create_req_vo.default_status is True:
            await self._assert_single_default_address(user_id, address.id)
        return address.id

    @override
    @transactional
    async def update_address(self, user_id: int, update_req_vo: AppAddressUpdateReqVO) -> None:
        """校验归属当前会员后，在同一会员锁内切换默认状态、更新地址并断言默认唯一。"""
        if update_req_vo.default_status is True:
            await self._lock_user_exists(user_id)
        await self._validate_address_exists(user_id, update_req_vo.id)
        if update_req_vo.default_status is True:
            await self.member_address_mapper.clear_default_by_user_id(
                user_id, exclude_id=update_req_vo.id
            )
        values = update_req_vo.to_write_dict(fields=self.WRITE_FIELDS)
        changed = await self.member_address_mapper.update_by_id_and_user_id(
            update_req_vo.id, user_id, values
        )
        if changed == 0:
            raise ServiceException(ErrorCodeConstants.ADDRESS_NOT_EXISTS)
        if update_req_vo.default_status is True:
            await self._assert_single_default_address(user_id, update_req_vo.id)

    @override
    @transactional
    async def delete_address(self, user_id: int, address_id: int) -> None:
        """校验归属当前会员后软删除收件地址。"""
        changed = await self.member_address_mapper.delete_by_id_and_user_id(address_id, user_id)
        if changed == 0:
            raise ServiceException(ErrorCodeConstants.ADDRESS_NOT_EXISTS)

    @override
    async def get_address(self, user_id: int, address_id: int) -> MemberAddressDO | None:
        """按会员编号与地址编号查询收件地址。"""
        return await self.member_address_mapper.select_by_id_and_user_id(address_id, user_id)

    @override
    async def get_address_list(self, user_id: int) -> list[MemberAddressDO]:
        """查询指定会员的全部收件地址列表。"""
        return await self.member_address_mapper.select_list_by_user_id_and_defaulted(user_id)

    @override
    async def get_default_user_address(self, user_id: int) -> MemberAddressDO | None:
        """查询指定会员的唯一默认收件地址；无默认返回 None，多条默认显式报冲突。"""
        addresses = await self.member_address_mapper.select_list_by_user_id_and_defaulted(
            user_id, True
        )
        if not addresses:
            return None
        if len(addresses) > 1:
            raise ServiceException(
                GlobalErrorCodeConstants.CONFLICT,
                user_id,
                msg="会员存在多条默认收件地址冲突：user_id={}",
                message_key="member.address.multiple_defaults",
            )
        return addresses[0]

    async def _lock_user_exists(self, user_id: int) -> None:
        user = await self.member_user_mapper.select_by_id_for_update(user_id)
        if user is None:
            raise ServiceException(ErrorCodeConstants.USER_NOT_EXISTS)

    async def _assert_single_default_address(self, user_id: int, expected_address_id: int) -> None:
        default_ids = await self.member_address_mapper.select_default_ids_by_user_id(user_id)
        if default_ids != [expected_address_id]:
            raise ServiceException(
                GlobalErrorCodeConstants.CONFLICT,
                user_id,
                msg="会员默认收件地址不唯一：user_id={}",
                message_key="member.address.default_conflict",
            )

    async def _validate_address_exists(self, user_id: int, address_id: int) -> MemberAddressDO:
        address = await self.member_address_mapper.select_by_id_and_user_id(address_id, user_id)
        if address is None:
            raise ServiceException(ErrorCodeConstants.ADDRESS_NOT_EXISTS)
        return address
