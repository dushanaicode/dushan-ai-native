from __future__ import annotations

from collections.abc import Collection
from typing import override

from framework.common.enums import StatusEnum
from framework.common.exception import IllegalArgumentException, ServiceException
from framework.common.page import PageResult
from framework.starter_database.public import (
    DatabaseErrorCodes,
    DatabaseException,
    transactional,
)
from framework.starter_di.public import Inject, service
from module_member.controller.admin.profile.vo.member_profile_index_page_req_vo import (
    MemberProfileIndexPageReqVO,
)
from module_member.controller.admin.profile.vo.member_profile_index_save_req_vo import (
    MemberProfileIndexSaveReqVO,
)
from module_member.dal.dataobject.profile.member_profile_index_do import MemberProfileIndexDO
from module_member.dal.mapper.profile.member_profile_index_mapper import MemberProfileIndexMapper
from module_member.definitions.constants.error_code_constants import ErrorCodeConstants
from module_member.service.profile.member_profile_index_service import MemberProfileIndexService


@service(interface=MemberProfileIndexService)
class MemberProfileIndexServiceImpl(MemberProfileIndexService):
    """会员画像指标 Service 实现类。"""

    WRITE_FIELDS = frozenset(
        {
            "code",
            "name",
            "category",
            "data_type",
            "source_type",
            "source_config",
            "description",
            "status",
        }
    )

    profile_index_mapper: MemberProfileIndexMapper = Inject()

    @override
    async def create_profile_index(self, create_req_vo: MemberProfileIndexSaveReqVO) -> int:
        """校验编码唯一性并创建画像指标，并发重码映射为 PROFILE_INDEX_CODE_EXISTS。"""
        if create_req_vo.id is not None:
            raise IllegalArgumentException(
                msg="新增画像指标不能指定编号", message_key="member.profile_index.id_not_allowed"
            )
        try:
            return await self._create_profile_index_tx(create_req_vo)
        except DatabaseException as error:
            if error.error_code is DatabaseErrorCodes.UNIQUE_VIOLATION:
                existing = await self.profile_index_mapper.select_by_code(create_req_vo.code)
                if existing is not None:
                    raise ServiceException(ErrorCodeConstants.PROFILE_INDEX_CODE_EXISTS) from error
            raise

    @transactional
    async def _create_profile_index_tx(self, create_req_vo: MemberProfileIndexSaveReqVO) -> int:
        await self._validate_code_unique(None, create_req_vo.code)
        values = create_req_vo.to_write_dict(fields=self.WRITE_FIELDS, exclude_unset=False)
        profile_index = MemberProfileIndexDO(**values)
        await self.profile_index_mapper.insert(profile_index)
        return profile_index.id

    @override
    async def update_profile_index(self, update_req_vo: MemberProfileIndexSaveReqVO) -> None:
        """锁定指标并校验编码唯一性后更新画像指标。"""
        if update_req_vo.id is None:
            raise IllegalArgumentException(
                msg="修改画像指标必须指定编号", message_key="member.profile_index.id_required"
            )
        profile_index_id = update_req_vo.id
        try:
            await self._update_profile_index_tx(profile_index_id, update_req_vo)
        except DatabaseException as error:
            if error.error_code is DatabaseErrorCodes.UNIQUE_VIOLATION:
                existing = await self.profile_index_mapper.select_by_code(update_req_vo.code)
                if existing is not None and existing.id != profile_index_id:
                    raise ServiceException(ErrorCodeConstants.PROFILE_INDEX_CODE_EXISTS) from error
            raise

    @transactional
    async def _update_profile_index_tx(
        self, profile_index_id: int, update_req_vo: MemberProfileIndexSaveReqVO
    ) -> None:
        await self._lock_exists(profile_index_id)
        await self._validate_code_unique(profile_index_id, update_req_vo.code)
        values = update_req_vo.to_write_dict(fields=self.WRITE_FIELDS, exclude_unset=True)
        await self.profile_index_mapper.update_by_id(
            MemberProfileIndexDO(id=profile_index_id, **values)
        )

    @override
    @transactional
    async def update_profile_index_status(self, profile_index_id: int, status: int) -> None:
        """锁定画像指标并仅更新其启用状态。"""
        if (
            isinstance(profile_index_id, bool)
            or not isinstance(profile_index_id, int)
            or profile_index_id <= 0
        ):
            raise IllegalArgumentException(msg="画像指标编号必须为正整数")
        if isinstance(status, bool) or not isinstance(status, int):
            raise IllegalArgumentException(msg="画像指标状态必须为整数")
        if StatusEnum.get_by_code(status) is None:
            raise IllegalArgumentException(msg="画像指标状态不在允许范围内")
        profile_index = await self._lock_exists(profile_index_id)
        if profile_index.status == status:
            return
        await self.profile_index_mapper.update_by_id(
            MemberProfileIndexDO(id=profile_index_id, status=status)
        )

    @override
    @transactional
    async def delete_profile_index(self, profile_index_id: int) -> None:
        """锁定并校验存在后软删除画像指标。"""
        await self._lock_exists(profile_index_id)
        await self.profile_index_mapper.delete_by_id(profile_index_id)

    @override
    async def get_profile_index(self, profile_index_id: int) -> MemberProfileIndexDO | None:
        """按编号查询画像指标。"""
        return await self.profile_index_mapper.select_by_id(profile_index_id)

    @override
    async def get_profile_index_list(
        self, ids: Collection[int] | None = None
    ) -> list[MemberProfileIndexDO]:
        """省略 ids 时返回全部画像指标，否则按编号批量查询。"""
        if ids is None:
            return await self.profile_index_mapper.select_all_ordered()
        return await self.profile_index_mapper.select_by_ids(ids)

    @override
    async def get_profile_index_page(
        self, page_req_vo: MemberProfileIndexPageReqVO
    ) -> PageResult[MemberProfileIndexDO]:
        """分页查询画像指标。"""
        return await self.profile_index_mapper.select_page(page_req_vo)

    async def _lock_exists(self, profile_index_id: int) -> MemberProfileIndexDO:
        profile_index = await self.profile_index_mapper.select_by_id_for_update(profile_index_id)
        if profile_index is None:
            raise ServiceException(ErrorCodeConstants.PROFILE_INDEX_NOT_EXISTS)
        return profile_index

    async def _validate_code_unique(self, profile_index_id: int | None, code: str) -> None:
        existing = await self.profile_index_mapper.select_by_code(code)
        if existing is not None and existing.id != profile_index_id:
            raise ServiceException(ErrorCodeConstants.PROFILE_INDEX_CODE_EXISTS)
