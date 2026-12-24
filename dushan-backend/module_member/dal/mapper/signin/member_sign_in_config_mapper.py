from __future__ import annotations

from sqlalchemy import select

from framework.starter_database.public import BaseMapper
from framework.starter_di.public import mapper
from module_member.dal.dataobject.signin.member_sign_in_config_do import MemberSignInConfigDO


@mapper()
class MemberSignInConfigMapper(BaseMapper[MemberSignInConfigDO]):
    """会员签到规则数据访问 Mapper。"""

    def __init__(self) -> None:
        super().__init__(MemberSignInConfigDO)

    async def select_by_id_for_update(self, config_id: int) -> MemberSignInConfigDO | None:
        """在事务内按主键行锁读取有效签到规则。"""
        result = await self.execute(
            select(MemberSignInConfigDO)
            .where(MemberSignInConfigDO.id == config_id)
            .with_for_update()
            .execution_options(populate_existing=True)
        )
        return result.scalar_one_or_none()

    async def select_by_day(self, day: int) -> MemberSignInConfigDO | None:
        """按签到天数查询规则记录。"""
        result = await self.read_from_primary(
            select(MemberSignInConfigDO).where(MemberSignInConfigDO.day == day)
        )
        return result.scalar_one_or_none()

    async def select_list_by_status(self, status: int) -> list[MemberSignInConfigDO]:
        """查询指定状态的签到规则列表，按天数升序返回。"""
        stmt = (
            select(MemberSignInConfigDO)
            .where(MemberSignInConfigDO.status == status)
            .order_by(MemberSignInConfigDO.day.asc(), MemberSignInConfigDO.id.asc())
        )
        result = await self.read(stmt)
        return list(result.scalars().all())
