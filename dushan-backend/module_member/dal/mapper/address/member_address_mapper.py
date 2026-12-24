from __future__ import annotations

from typing import Any

from sqlalchemy import select

from framework.starter_database.public import BaseMapper
from framework.starter_di.public import mapper
from module_member.dal.dataobject.address.member_address_do import MemberAddressDO


@mapper()
class MemberAddressMapper(BaseMapper[MemberAddressDO]):
    """会员收件地址数据访问 Mapper，所有用户态单条读写均强制绑定 user_id。"""

    def __init__(self) -> None:
        super().__init__(MemberAddressDO)

    async def select_by_id_and_user_id(
        self, address_id: int, user_id: int
    ) -> MemberAddressDO | None:
        """按地址编号与归属会员编号查询有效地址。"""
        result = await self.read_from_primary(
            select(MemberAddressDO).where(
                MemberAddressDO.id == address_id,
                MemberAddressDO.user_id == user_id,
            )
        )
        return result.scalar_one_or_none()

    async def select_list_by_user_id_and_defaulted(
        self, user_id: int, defaulted: bool | None = None
    ) -> list[MemberAddressDO]:
        """按归属会员编号与可选默认状态查询地址列表，默认地址优先。"""
        stmt = select(MemberAddressDO).where(MemberAddressDO.user_id == user_id)
        if defaulted is not None:
            stmt = stmt.where(MemberAddressDO.default_status.is_(defaulted))
        stmt = stmt.order_by(MemberAddressDO.default_status.desc(), MemberAddressDO.id.desc())
        result = await self.read(stmt)
        return list(result.scalars().all())

    async def select_default_ids_by_user_id(self, user_id: int) -> list[int]:
        """从主库查询指定会员当前全部有效默认收件地址编号（升序）。"""
        result = await self.read_from_primary(
            select(MemberAddressDO.id)
            .where(
                MemberAddressDO.user_id == user_id,
                MemberAddressDO.default_status.is_(True),
            )
            .order_by(MemberAddressDO.id.asc())
        )
        return list(result.scalars().all())

    async def clear_default_by_user_id(self, user_id: int, exclude_id: int | None = None) -> int:
        """在事务内先按主库定位默认地址主键再精确清除，避免空范围间隙锁。"""
        default_ids = await self.select_default_ids_by_user_id(user_id)
        target_ids = (
            [item for item in default_ids if item != exclude_id]
            if exclude_id is not None
            else default_ids
        )
        if not target_ids:
            return 0
        return await self.update_by_condition(
            {"default_status": False},
            MemberAddressDO.id.in_(target_ids),
            MemberAddressDO.user_id == user_id,
            MemberAddressDO.default_status.is_(True),
        )

    async def update_by_id_and_user_id(
        self, address_id: int, user_id: int, values: dict[str, Any]
    ) -> int:
        """按地址编号与归属会员编号原子更新地址业务字段。"""
        return await self.update_by_condition(
            values,
            MemberAddressDO.id == address_id,
            MemberAddressDO.user_id == user_id,
        )

    async def delete_by_id_and_user_id(self, address_id: int, user_id: int) -> int:
        """按地址编号与归属会员编号软删除收件地址。"""
        return await self.soft_delete_by_condition(
            MemberAddressDO.id == address_id,
            MemberAddressDO.user_id == user_id,
        )
