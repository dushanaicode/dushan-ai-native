from typing import TypeVar

from sqlalchemy import select
from sqlalchemy.sql import ColumnElement

from framework.starter_database.public import BaseDO, BaseMapper

T = TypeVar("T", bound=BaseDO)


class PayMapper(BaseMapper[T]):
    """复核始终读主库。锁定读必须加入调用方的写事务，刷新会话内旧快照。"""

    async def find(self, *conditions: ColumnElement[bool], lock: bool = False) -> T | None:
        stmt = select(self.model).where(*conditions).execution_options(populate_existing=True)
        if lock:
            if not self.session_provider.in_transaction():
                raise RuntimeError("pay.lock.transaction_required")
            return (await self.execute(stmt.with_for_update())).scalar_one_or_none()
        return (await self.read_from_primary(stmt)).scalar_one_or_none()

    async def by_id(self, identifier: int, *, lock: bool = False) -> T | None:
        return await self.find(self.model.id == identifier, lock=lock)
