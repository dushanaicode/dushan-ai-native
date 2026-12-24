from __future__ import annotations

from collections.abc import Collection
from typing import override

from framework.common.enums import StatusEnum
from framework.common.exception import (
    GlobalErrorCodeConstants,
    IllegalArgumentException,
    ServiceException,
)
from framework.common.page import PageResult
from framework.starter_database.public import (
    DatabaseErrorCodes,
    DatabaseException,
    transactional,
)
from framework.starter_di.public import Inject, service
from module_member.controller.admin.group.vo.member_group_create_req_vo import (
    MemberGroupCreateReqVO,
)
from module_member.controller.admin.group.vo.member_group_page_req_vo import MemberGroupPageReqVO
from module_member.controller.admin.group.vo.member_group_update_req_vo import (
    MemberGroupUpdateReqVO,
)
from module_member.dal.dataobject.group.member_group_do import MemberGroupDO
from module_member.dal.mapper.group.member_group_mapper import MemberGroupMapper
from module_member.dal.mapper.user.member_user_mapper import MemberUserMapper
from module_member.definitions.constants.error_code_constants import ErrorCodeConstants
from module_member.service.group.member_group_service import MemberGroupService


@service(interface=MemberGroupService)
class MemberGroupServiceImpl(MemberGroupService):
    """会员分组业务服务实现。"""

    member_group_mapper: MemberGroupMapper = Inject()
    member_user_mapper: MemberUserMapper = Inject()

    @override
    async def create_group(self, create_req_vo: MemberGroupCreateReqVO) -> int:
        """校验分组名称全局唯一后创建分组，并发重名映射为 GROUP_NAME_EXISTS。"""
        try:
            return await self._create_group_tx(create_req_vo)
        except DatabaseException as error:
            if error.error_code is DatabaseErrorCodes.UNIQUE_VIOLATION:
                existing = await self.member_group_mapper.select_by_name(create_req_vo.name)
                if existing is not None:
                    raise ServiceException(ErrorCodeConstants.GROUP_NAME_EXISTS) from error
            raise

    @transactional
    async def _create_group_tx(self, create_req_vo: MemberGroupCreateReqVO) -> int:
        await self._validate_group_name_unique(None, create_req_vo.name)
        group = MemberGroupDO(
            **create_req_vo.to_write_dict(fields={"name", "remark", "status"}, exclude_unset=False)
        )
        await self.member_group_mapper.insert(group)
        return group.id

    @override
    async def update_group(self, update_req_vo: MemberGroupUpdateReqVO) -> None:
        """锁定分组并校验名称全局唯一后更新分组。"""
        try:
            await self._update_group_tx(update_req_vo)
        except DatabaseException as error:
            if error.error_code is DatabaseErrorCodes.UNIQUE_VIOLATION:
                existing = await self.member_group_mapper.select_by_name(update_req_vo.name)
                if existing is not None and existing.id != update_req_vo.id:
                    raise ServiceException(ErrorCodeConstants.GROUP_NAME_EXISTS) from error
            raise

    @transactional
    async def _update_group_tx(self, update_req_vo: MemberGroupUpdateReqVO) -> None:
        await self._lock_group_exists(update_req_vo.id)
        await self._validate_group_name_unique(update_req_vo.id, update_req_vo.name)
        values = update_req_vo.to_write_dict(fields={"name", "remark", "status"})
        await self.member_group_mapper.update_by_id(MemberGroupDO(id=update_req_vo.id, **values))

    @override
    @transactional
    async def update_group_status(self, group_id: int, status: int) -> None:
        """锁定会员分组并仅更新其启用状态。"""
        if isinstance(group_id, bool) or not isinstance(group_id, int) or group_id <= 0:
            raise IllegalArgumentException(msg="会员分组编号必须为正整数")
        if isinstance(status, bool) or not isinstance(status, int):
            raise IllegalArgumentException(msg="会员分组状态必须为整数")
        if StatusEnum.get_by_code(status) is None:
            raise IllegalArgumentException(msg="会员分组状态不在允许范围内")
        group = await self._lock_group_exists(group_id)
        if group.status == status:
            return
        await self.member_group_mapper.update_by_id(MemberGroupDO(id=group_id, status=status))

    @override
    async def lock_group_for_assignment(
        self, group_id: int, *, require_enabled: bool
    ) -> MemberGroupDO:
        """在事务内行锁分组并校验存在；分配新分组时要求分组处于启用状态。"""
        group = await self._lock_group_exists(group_id)
        if require_enabled and group.status != StatusEnum.ENABLE.code:
            raise ServiceException(
                GlobalErrorCodeConstants.CONFLICT,
                msg="会员分组已禁用，无法分配给会员",
                message_key="member.group.disabled",
            )
        return group

    @override
    @transactional
    async def delete_group(self, group_id: int) -> None:
        """锁定分组并校验无会员归属后软删除分组。"""
        await self._lock_group_exists(group_id)
        await self._validate_group_has_user(group_id)
        await self.member_group_mapper.delete_by_id(group_id)

    @override
    async def get_group(self, group_id: int) -> MemberGroupDO | None:
        """按编号查询会员分组。"""
        return await self.member_group_mapper.select_by_id(group_id)

    @override
    async def get_group_list(self, ids: Collection[int]) -> list[MemberGroupDO]:
        """按编号集合批量查询会员分组。"""
        return await self.member_group_mapper.select_by_ids(ids)

    @override
    async def get_group_page(self, page_req_vo: MemberGroupPageReqVO) -> PageResult[MemberGroupDO]:
        """分页查询会员分组。"""
        return await self.member_group_mapper.select_page(page_req_vo)

    @override
    async def get_group_list_by_status(self, status: int) -> list[MemberGroupDO]:
        """按状态查询会员分组列表。"""
        return await self.member_group_mapper.select_list_by_status(status)

    @override
    async def get_enable_group_list(self) -> list[MemberGroupDO]:
        """查询已启用的会员分组列表。"""
        return await self.get_group_list_by_status(StatusEnum.ENABLE.code)

    async def _lock_group_exists(self, group_id: int) -> MemberGroupDO:
        group = await self.member_group_mapper.select_by_id_for_update(group_id)
        if group is None:
            raise ServiceException(ErrorCodeConstants.GROUP_NOT_EXISTS)
        return group

    async def _validate_group_name_unique(self, group_id: int | None, name: str) -> None:
        existing = await self.member_group_mapper.select_by_name(name)
        if existing is not None and (group_id is None or existing.id != group_id):
            raise ServiceException(ErrorCodeConstants.GROUP_NAME_EXISTS)

    async def _validate_group_has_user(self, group_id: int) -> None:
        count = await self.member_user_mapper.select_count_by_group_id(group_id)
        if count > 0:
            raise ServiceException(ErrorCodeConstants.GROUP_HAS_USER)
