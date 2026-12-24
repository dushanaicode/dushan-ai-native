from __future__ import annotations

from collections.abc import Collection

from sqlalchemy import select, update

from framework.starter_database.public import BaseMapper
from framework.starter_di.public import mapper
from module_member.dal.dataobject.point.member_point_account_do import MemberPointAccountDO


@mapper()
class MemberPointAccountMapper(BaseMapper[MemberPointAccountDO]):
    """会员积分账户数据访问 Mapper。"""

    def __init__(self) -> None:
        super().__init__(MemberPointAccountDO)

    async def select_by_user_id(self, user_id: int) -> MemberPointAccountDO | None:
        """按会员编号查询积分账户。"""
        result = await self.read_from_primary(
            select(MemberPointAccountDO).where(MemberPointAccountDO.user_id == user_id)
        )
        return result.scalar_one_or_none()

    async def select_by_user_ids(self, user_ids: Collection[int]) -> list[MemberPointAccountDO]:
        """按会员编号集合批量查询积分账户。"""
        if not user_ids:
            return []
        result = await self.read(
            select(MemberPointAccountDO).where(MemberPointAccountDO.user_id.in_(user_ids))
        )
        return list(result.scalars().all())

    async def select_by_id_for_update(self, account_id: int) -> MemberPointAccountDO | None:
        """在事务内按主键精确加行锁并刷新读取会员积分账户，避免二级索引间隙锁。"""
        result = await self.execute(
            select(MemberPointAccountDO)
            .where(MemberPointAccountDO.id == account_id)
            .with_for_update()
            .execution_options(populate_existing=True)
        )
        return result.scalar_one_or_none()

    async def select_by_user_id_for_update(self, user_id: int) -> MemberPointAccountDO | None:
        """在事务内按完整唯一键锁定并刷新读取会员积分账户。"""
        result = await self.execute(
            select(MemberPointAccountDO)
            .where(
                MemberPointAccountDO.user_id == user_id,
                MemberPointAccountDO.active_key == 1,
            )
            .with_for_update()
            .execution_options(populate_existing=True)
        )
        return result.scalar_one_or_none()

    async def update_balance_by_id(
        self,
        account_id: int,
        *,
        inc_balance: int = 0,
        inc_frozen: int = 0,
        inc_earned: int = 0,
        inc_used: int = 0,
        inc_expired: int = 0,
    ) -> int:
        """按主键原子更新积分账户余额、累计统计与乐观锁版本号，防止扣减为负与间隙锁。"""
        stmt = update(MemberPointAccountDO).where(MemberPointAccountDO.id == account_id)
        if inc_balance < 0:
            stmt = stmt.where(MemberPointAccountDO.balance >= -inc_balance)
        if inc_frozen < 0:
            stmt = stmt.where(MemberPointAccountDO.frozen >= -inc_frozen)
        stmt = stmt.values(
            balance=MemberPointAccountDO.balance + inc_balance,
            frozen=MemberPointAccountDO.frozen + inc_frozen,
            total_earned=MemberPointAccountDO.total_earned + inc_earned,
            total_used=MemberPointAccountDO.total_used + inc_used,
            total_expired=MemberPointAccountDO.total_expired + inc_expired,
            version=MemberPointAccountDO.version + 1,
        ).execution_options(synchronize_session=False)
        result = await self.write(stmt)
        return result.rowcount
