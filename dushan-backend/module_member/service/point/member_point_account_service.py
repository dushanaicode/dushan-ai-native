from collections.abc import Collection
from datetime import datetime
from typing import Protocol, runtime_checkable

from module_member.dal.dataobject.point.member_point_account_do import MemberPointAccountDO
from module_member.service.point.bo.member_point_operate_bo import MemberPointOperateBO


@runtime_checkable
class MemberPointAccountService(Protocol):
    """会员积分账户服务接口。"""

    async def get_point_account(self, user_id: int) -> MemberPointAccountDO | None:
        """查询会员积分账户，未创建账户时返回 None（不在只读路径隐式建户）。"""
        ...

    async def get_point_account_list(self, user_ids: Collection[int]) -> list[MemberPointAccountDO]:
        """按会员编号集合批量查询积分账户。"""
        ...

    async def add_point(self, req_bo: MemberPointOperateBO, *, now: datetime | None = None) -> None:
        """原子增加会员积分，按幂等键防重，并同步 member_user.point。"""
        ...

    async def reduce_point(
        self, req_bo: MemberPointOperateBO, *, now: datetime | None = None
    ) -> None:
        """原子扣减会员积分（余额不出现负数、按幂等键防重、FIFO 扣减可用批次）。"""
        ...

    async def freeze_point(
        self, req_bo: MemberPointOperateBO, *, now: datetime | None = None
    ) -> None:
        """原子冻结会员积分，锁内先结清到期批次、按原批次锁定到期日并同步 member_user.point。"""
        ...

    async def unfreeze_point(
        self, req_bo: MemberPointOperateBO, *, now: datetime | None = None
    ) -> None:
        """原子解冻会员积分，原批次未到期部分返还可用余额，已到期部分转入过期核销。"""
        ...

    async def expire_point_records(
        self, *, now: datetime | None = None, batch_size: int = 500
    ) -> tuple[int, int]:
        """分批清理已到期积分记录，返回 (受影响会员数, 清理总积分数)。"""
        ...
