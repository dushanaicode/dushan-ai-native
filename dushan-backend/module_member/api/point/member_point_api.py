from collections.abc import Collection
from typing import Protocol, runtime_checkable

from module_member.api.point.dto.member_admin_point_update_req_dto import (
    MemberAdminPointUpdateReqDTO,
)
from module_member.api.point.dto.member_point_account_resp_dto import MemberPointAccountRespDTO
from module_member.api.point.dto.member_point_operate_req_dto import MemberPointOperateReqDTO


@runtime_checkable
class MemberPointApi(Protocol):
    """会员积分跨模块 API 接口。"""

    async def get_point_account(self, user_id: int) -> MemberPointAccountRespDTO | None:
        """查询会员积分账户，未建户时返回 None。"""
        ...

    async def get_point_account_map(
        self, user_ids: Collection[int]
    ) -> dict[int, MemberPointAccountRespDTO]:
        """按会员编号集合批量查询积分账户并按会员编号映射。"""
        ...

    async def add_point(self, req_dto: MemberPointOperateReqDTO) -> None:
        """幂等增加会员积分。"""
        ...

    async def reduce_point(self, req_dto: MemberPointOperateReqDTO) -> None:
        """幂等扣减会员积分。"""
        ...

    async def freeze_point(self, req_dto: MemberPointOperateReqDTO) -> None:
        """幂等冻结会员积分。"""
        ...

    async def unfreeze_point(self, req_dto: MemberPointOperateReqDTO) -> None:
        """幂等解冻会员积分。"""
        ...

    async def update_user_point_by_admin(self, req_dto: MemberAdminPointUpdateReqDTO) -> None:
        """后台管理员按调用方传入的稳定 biz_id 幂等调增/调减会员积分。"""
        ...
