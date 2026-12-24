from collections.abc import Collection
from typing import Protocol, runtime_checkable

from module_member.controller.admin.level.vo.level.member_level_list_req_vo import (
    MemberLevelListReqVO,
)
from module_member.controller.admin.level.vo.level.member_level_save_req_vo import (
    MemberLevelSaveReqVO,
)
from module_member.dal.dataobject.level.member_level_do import MemberLevelDO
from module_member.definitions.enums.level.member_experience_biz_type_enum import (
    MemberExperienceBizTypeEnum,
)


@runtime_checkable
class MemberLevelService(Protocol):
    """会员等级服务接口。"""

    async def create_level(self, create_req_vo: MemberLevelSaveReqVO) -> int:
        """创建会员等级并返回主键编号。"""
        ...

    async def update_level(self, update_req_vo: MemberLevelSaveReqVO) -> None:
        """更新会员等级。"""
        ...

    async def update_level_status(self, level_id: int, status: int) -> None:
        """锁定并仅更新会员等级状态。"""
        ...

    async def delete_level(self, level_id: int) -> None:
        """删除会员等级，存在归属会员时拒绝删除。"""
        ...

    async def get_level(self, level_id: int) -> MemberLevelDO | None:
        """按编号查询会员等级。"""
        ...

    async def get_level_list(self, ids: Collection[int]) -> list[MemberLevelDO]:
        """按编号集合批量查询会员等级。"""
        ...

    async def get_level_list_by_vo(self, list_req_vo: MemberLevelListReqVO) -> list[MemberLevelDO]:
        """按条件查询会员等级列表。"""
        ...

    async def get_enable_level_list(self) -> list[MemberLevelDO]:
        """查询启用状态的会员等级列表（按等级序号升序）。"""
        ...

    async def update_user_level(self, user_id: int, level_id: int | None, reason: str) -> None:
        """管理员调整或取消会员等级，同步写入等级与经验记录。"""
        ...

    async def add_experience(
        self,
        user_id: int,
        experience: int,
        biz_type: MemberExperienceBizTypeEnum,
        biz_id: str,
    ) -> None:
        """增减会员经验并在同事务内重算等级。"""
        ...

    async def calculate_new_level(self, user_id: int, experience: int) -> None:
        """按最新经验值重算并更新会员等级。"""
        ...
