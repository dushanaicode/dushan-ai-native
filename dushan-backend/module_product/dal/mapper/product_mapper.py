from typing import TypeVar

from sqlalchemy import select
from sqlalchemy.sql import ColumnElement

from framework.starter_database.public import BaseDO, BaseMapper

T = TypeVar("T", bound=BaseDO)


class ProductMapper(BaseMapper[T]):
    """写服务锁内复核，按主键顺序获取当前行，刷新身份映射中的旧对象。"""

    async def lock_rows(self, *conditions: ColumnElement[bool]) -> list[T]:
        statement = (
            select(self.model)
            .where(*conditions)
            .order_by(self.model.id)
            .with_for_update()
            .execution_options(populate_existing=True)
        )
        return list((await self.execute(statement)).scalars())

    async def lock(self, identifier: int) -> T | None:
        rows = await self.lock_rows(self.model.id == identifier)
        return rows[0] if rows else None

    async def referenced(self, *conditions: ColumnElement[bool]) -> bool:
        statement = select(self.model.id).where(*conditions).limit(1)
        # 已发现引用就拒绝，避免禁用分类时先锁二级索引、再与下架争抢商品主键。
        # 快照看不到引用不能证明可禁用，仍须当前读复核并发上架。
        if (await self.read_from_primary(statement)).scalar_one_or_none() is not None:
            return True
        return (await self.execute(statement.with_for_update())).scalar_one_or_none() is not None
