from __future__ import annotations

from sqlalchemy import select

from framework.starter_database.public import BaseMapper
from framework.starter_di.public import mapper
from module_member.dal.dataobject.identity.member_identity_do import MemberIdentityDO


@mapper()
class MemberIdentityMapper(BaseMapper[MemberIdentityDO]):
    """会员身份凭证数据访问 Mapper。"""

    def __init__(self) -> None:
        super().__init__(MemberIdentityDO)

    async def insert_in_savepoint(self, obj: MemberIdentityDO) -> MemberIdentityDO:
        """在保存点内插入身份凭证并刷盘；唯一冲突时仅回滚保存点，不将外层事务标为 rollback_only。"""
        async with self.session_provider.transaction(
            source=self.datasource, propagation="nested"
        ) as session:
            session.add(obj)
            await session.flush()
            return obj

    async def select_by_type_and_identifier(
        self, identity_type: int, identifier: str
    ) -> MemberIdentityDO | None:
        """按身份类型与唯一标识查询有效凭证记录。"""
        result = await self.read_from_primary(
            select(MemberIdentityDO).where(
                MemberIdentityDO.identity_type == identity_type,
                MemberIdentityDO.identifier == identifier,
            )
        )
        return result.scalar_one_or_none()

    async def select_by_type_and_identifier_for_update(
        self, identity_type: int, identifier: str
    ) -> MemberIdentityDO | None:
        """在事务内按身份类型与唯一标识行锁当前读有效凭证，绕过旧快照并序列化并发绑定。"""
        result = await self.execute(
            select(MemberIdentityDO)
            .where(
                MemberIdentityDO.identity_type == identity_type,
                MemberIdentityDO.identifier == identifier,
            )
            .with_for_update()
            .execution_options(populate_existing=True)
        )
        return result.scalar_one_or_none()

    async def select_list_by_user_id(self, user_id: int) -> list[MemberIdentityDO]:
        """查询指定会员的全部身份凭证。"""
        result = await self.read(
            select(MemberIdentityDO).where(MemberIdentityDO.user_id == user_id)
        )
        return list(result.scalars().all())

    async def select_list_by_user_id_and_type(
        self, user_id: int, identity_type: int
    ) -> list[MemberIdentityDO]:
        """主库查询指定会员在某一凭证类型下的全部有效记录。"""
        result = await self.read_from_primary(
            select(MemberIdentityDO)
            .where(
                MemberIdentityDO.user_id == user_id,
                MemberIdentityDO.identity_type == identity_type,
            )
            .order_by(MemberIdentityDO.id.asc())
        )
        return list(result.scalars().all())

    async def soft_delete_by_id_and_user_id(self, identity_id: int, user_id: int) -> int:
        """按主键与归属会员编号软删除身份凭证。"""
        return await self.soft_delete_by_condition(
            MemberIdentityDO.id == identity_id,
            MemberIdentityDO.user_id == user_id,
        )
