from __future__ import annotations

from sqlalchemy import select

from framework.starter_database.public import BaseMapper
from framework.starter_di.public import mapper
from module_member.dal.dataobject.config.member_config_do import MemberConfigDO


@mapper()
class MemberConfigMapper(BaseMapper[MemberConfigDO]):
    """会员积分配置数据访问 Mapper。"""

    def __init__(self) -> None:
        super().__init__(MemberConfigDO)

    async def select_first(self) -> MemberConfigDO | None:
        """读取唯一有效的会员积分配置记录。"""
        result = await self.read_from_primary(
            select(MemberConfigDO).order_by(MemberConfigDO.id.asc()).limit(1)
        )
        return result.scalar_one_or_none()

    async def select_by_id_for_update(self, config_id: int) -> MemberConfigDO | None:
        """在事务内按主键行锁读取有效会员积分配置。"""
        result = await self.execute(
            select(MemberConfigDO)
            .where(MemberConfigDO.id == config_id)
            .with_for_update()
            .execution_options(populate_existing=True)
        )
        return result.scalar_one_or_none()
