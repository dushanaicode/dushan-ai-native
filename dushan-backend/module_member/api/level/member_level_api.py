from collections.abc import Collection
from typing import Protocol, runtime_checkable

from module_member.api.level.dto.member_experience_operate_req_dto import (
    MemberExperienceOperateReqDTO,
)
from module_member.api.level.dto.member_level_resp_dto import MemberLevelRespDTO
from module_member.api.level.dto.member_user_level_update_req_dto import (
    MemberUserLevelUpdateReqDTO,
)


@runtime_checkable
class MemberLevelApi(Protocol):
    """会员等级与经验跨模块 API 接口。"""

    async def get_member_level(self, level_id: int) -> MemberLevelRespDTO | None:
        """按编号查询会员等级，不存在时返回 None。"""
        ...

    async def get_member_level_list(self, level_ids: Collection[int]) -> list[MemberLevelRespDTO]:
        """按编号集合批量查询会员等级。"""
        ...

    async def get_member_level_map(
        self, level_ids: Collection[int]
    ) -> dict[int, MemberLevelRespDTO]:
        """按编号集合批量查询会员等级并按编号索引。"""
        ...

    async def update_user_level(self, req_dto: MemberUserLevelUpdateReqDTO) -> None:
        """后台管理员调整或取消指定会员的等级。"""
        ...

    async def add_experience(self, req_dto: MemberExperienceOperateReqDTO) -> None:
        """增加会员经验并同步重算等级。"""
        ...

    async def reduce_experience(self, req_dto: MemberExperienceOperateReqDTO) -> None:
        """扣减会员经验并同步重算等级。"""
        ...
