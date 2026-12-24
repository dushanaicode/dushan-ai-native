from __future__ import annotations

from collections.abc import Collection
from typing import override

from framework.common.exception import IllegalArgumentException, ServiceException
from framework.common.page import PageResult
from framework.starter_database.public import (
    DatabaseErrorCodes,
    DatabaseException,
    transactional,
)
from framework.starter_di.public import Inject, service
from module_member.controller.admin.tag.vo.member_tag_create_req_vo import MemberTagCreateReqVO
from module_member.controller.admin.tag.vo.member_tag_page_req_vo import MemberTagPageReqVO
from module_member.controller.admin.tag.vo.member_tag_update_req_vo import MemberTagUpdateReqVO
from module_member.controller.admin.tag.vo.member_user_tag_update_req_vo import (
    MemberUserTagUpdateReqVO,
)
from module_member.dal.dataobject.tag.member_tag_do import MemberTagDO
from module_member.dal.mapper.tag.member_tag_mapper import MemberTagMapper
from module_member.dal.mapper.user.member_user_mapper import MemberUserMapper
from module_member.definitions.constants.error_code_constants import ErrorCodeConstants
from module_member.definitions.enums.tag.member_tag_action_enum import MemberTagActionEnum
from module_member.service.segment.member_segment_service import MemberSegmentService
from module_member.service.tag.member_tag_service import MemberTagService


@service(interface=MemberTagService)
class MemberTagServiceImpl(MemberTagService):
    """会员标签业务服务实现。"""

    MAX_BATCH_USER_IDS = 200
    MAX_BATCH_TAG_IDS = 100

    member_tag_mapper: MemberTagMapper = Inject()
    member_user_mapper: MemberUserMapper = Inject()
    member_segment_service: MemberSegmentService = Inject()

    @override
    async def create_tag(self, create_req_vo: MemberTagCreateReqVO) -> int:
        """校验标签名称全局唯一后创建标签，并发重名映射为 TAG_NAME_EXISTS。"""
        try:
            return await self._create_tag_tx(create_req_vo)
        except DatabaseException as error:
            if error.error_code is DatabaseErrorCodes.UNIQUE_VIOLATION:
                existing = await self.member_tag_mapper.select_by_name(create_req_vo.name)
                if existing is not None:
                    raise ServiceException(ErrorCodeConstants.TAG_NAME_EXISTS) from error
            raise

    @transactional
    async def _create_tag_tx(self, create_req_vo: MemberTagCreateReqVO) -> int:
        await self._validate_tag_name_unique(None, create_req_vo.name)
        tag = MemberTagDO(**create_req_vo.to_write_dict(fields={"name"}, exclude_unset=False))
        await self.member_tag_mapper.insert(tag)
        return tag.id

    @override
    async def update_tag(self, update_req_vo: MemberTagUpdateReqVO) -> None:
        """锁定标签并校验名称全局唯一后更新标签。"""
        try:
            await self._update_tag_tx(update_req_vo)
        except DatabaseException as error:
            if error.error_code is DatabaseErrorCodes.UNIQUE_VIOLATION:
                existing = await self.member_tag_mapper.select_by_name(update_req_vo.name)
                if existing is not None and existing.id != update_req_vo.id:
                    raise ServiceException(ErrorCodeConstants.TAG_NAME_EXISTS) from error
            raise

    @transactional
    async def _update_tag_tx(self, update_req_vo: MemberTagUpdateReqVO) -> None:
        await self._lock_tag_exists(update_req_vo.id)
        await self._validate_tag_name_unique(update_req_vo.id, update_req_vo.name)
        values = update_req_vo.to_write_dict(fields={"name"})
        await self.member_tag_mapper.update_by_id(MemberTagDO(id=update_req_vo.id, **values))

    @override
    @transactional
    async def delete_tag(self, tag_id: int) -> None:
        """锁定标签并校验无会员引用后软删除标签。"""
        await self._lock_tag_exists(tag_id)
        await self._validate_tag_has_user(tag_id)
        await self.member_tag_mapper.delete_by_id(tag_id)

    @override
    async def get_tag(self, tag_id: int) -> MemberTagDO | None:
        """按编号查询会员标签。"""
        return await self.member_tag_mapper.select_by_id(tag_id)

    @override
    async def get_tag_list(self, ids: Collection[int] | None = None) -> list[MemberTagDO]:
        """查询标签列表；ids 为 None 返回全部标签，为空集合返回空列表。"""
        if ids is None:
            return await self.member_tag_mapper.select_all_list()
        return await self.member_tag_mapper.select_by_ids(ids)

    @override
    async def validate_tag_list(self, ids: Collection[int]) -> None:
        """按主键升序锁定并校验标签编号集合全部存在。"""
        ordered_ids = sorted(set(ids))
        if not ordered_ids:
            return
        existing_ids = {
            tag.id for tag in await self.member_tag_mapper.select_by_ids_for_update(ordered_ids)
        }
        if len(existing_ids) != len(ordered_ids):
            raise ServiceException(ErrorCodeConstants.TAG_NOT_EXISTS)

    @override
    async def get_tag_page(self, page_req_vo: MemberTagPageReqVO) -> PageResult[MemberTagDO]:
        """分页查询会员标签。"""
        return await self.member_tag_mapper.select_page(page_req_vo)

    @override
    @transactional
    async def update_user_tag(self, req_vo: MemberUserTagUpdateReqVO) -> None:
        """事务内按稳定顺序先锁会员再锁标签，基于最新集合增量打标或移出。"""
        ordered_user_ids = sorted(set(req_vo.user_ids))
        ordered_tag_ids = sorted(set(req_vo.tag_ids))
        if len(ordered_user_ids) > self.MAX_BATCH_USER_IDS:
            raise IllegalArgumentException(
                msg=f"单次批量操作最多支持 {self.MAX_BATCH_USER_IDS} 位会员"
            )
        if len(ordered_tag_ids) > self.MAX_BATCH_TAG_IDS:
            raise IllegalArgumentException(
                msg=f"单次批量操作最多支持 {self.MAX_BATCH_TAG_IDS} 个标签"
            )

        users = await self.member_user_mapper.select_by_ids_for_update(ordered_user_ids)
        user_map = {user.id: user for user in users}
        if len(user_map) != len(ordered_user_ids):
            raise ServiceException(ErrorCodeConstants.USER_NOT_EXISTS)

        await self.validate_tag_list(ordered_tag_ids)

        target_tag_ids = set(ordered_tag_ids)
        updates: list[dict[str, object]] = []
        for user_id in ordered_user_ids:
            user = user_map[user_id]
            current_ids = {int(item) for item in user.tag_ids}
            if req_vo.action == MemberTagActionEnum.ADD.code:
                updated_ids = current_ids | target_tag_ids
            else:
                updated_ids = current_ids - target_tag_ids
            next_tag_ids = [str(item) for item in sorted(updated_ids)]
            if next_tag_ids != user.tag_ids:
                updates.append({"id": user.id, "tag_ids": next_tag_ids})

        if updates:
            await self.member_user_mapper.update_batch(updates)
            await self.member_segment_service.invalidate_segments_by_fields(("tag_ids",))

    async def _lock_tag_exists(self, tag_id: int) -> MemberTagDO:
        tag = await self.member_tag_mapper.select_by_id_for_update(tag_id)
        if tag is None:
            raise ServiceException(ErrorCodeConstants.TAG_NOT_EXISTS)
        return tag

    async def _validate_tag_name_unique(self, tag_id: int | None, name: str) -> None:
        existing = await self.member_tag_mapper.select_by_name(name)
        if existing is not None and (tag_id is None or existing.id != tag_id):
            raise ServiceException(ErrorCodeConstants.TAG_NAME_EXISTS)

    async def _validate_tag_has_user(self, tag_id: int) -> None:
        count = await self.member_user_mapper.select_count_by_tag_id(tag_id)
        if count > 0:
            raise ServiceException(ErrorCodeConstants.TAG_HAS_USER)
