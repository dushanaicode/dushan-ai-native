from __future__ import annotations

from collections.abc import Collection
from typing import Protocol, runtime_checkable

from module_member.api.user.dto.member_user_resp_dto import MemberUserRespDTO


@runtime_checkable
class MemberUserApi(Protocol):
    """会员用户跨模块 API 接口。"""

    async def get_user(self, user_id: int) -> MemberUserRespDTO | None:
        """按编号查询会员信息。"""
        ...

    async def lock_enabled_user(self, user_id: int) -> bool:
        """在调用方写事务内锁定会员，不存在或未启用时返回 False。"""
        ...

    async def get_user_list(self, ids: Collection[int]) -> list[MemberUserRespDTO]:
        """按编号集合批量查询会员信息。"""
        ...

    async def get_user_map(self, ids: Collection[int]) -> dict[int, MemberUserRespDTO]:
        """按编号集合查询会员编号到会员 DTO 的映射。"""
        ...

    async def get_user_list_by_nickname(self, nickname: str) -> list[MemberUserRespDTO]:
        """按昵称模糊查询会员信息列表。"""
        ...

    async def get_user_by_mobile(self, mobile: str) -> MemberUserRespDTO | None:
        """按手机号精确查询会员信息。"""
        ...

    async def validate_user(self, user_id: int) -> None:
        """校验会员存在，不存在时抛出 USER_NOT_EXISTS。"""
        ...

    async def eligible_service_ids(self, ids: Collection[int]) -> set[int]:
        """仅返回可接待的会员编号。"""
        ...
