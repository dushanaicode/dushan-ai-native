from __future__ import annotations

from sqlalchemy import select

from framework.starter_di.public import mapper
from module_pay.dal.dataobject.pay_app_do import PayAppDO
from module_pay.dal.mapper.pay_mapper import PayMapper


@mapper()
class PayAppMapper(PayMapper[PayAppDO]):
    def __init__(self) -> None:
        super().__init__(PayAppDO)

    async def by_code(self, app_code: str, *, lock: bool = False) -> PayAppDO | None:
        return await self.find(PayAppDO.app_code == app_code, lock=lock)

    async def names(self, ids: set[int]) -> dict[int, str]:
        if not ids:
            return {}
        rows = await self.read_from_primary(
            select(PayAppDO.id, PayAppDO.name).where(PayAppDO.id.in_(ids))
        )
        return dict(rows.all())

    async def update_version(self, identifier: int, version: int, *, name: str) -> bool:
        return (
            await self.update_by_condition(
                {"name": name, "version": version + 1},
                PayAppDO.id == identifier,
                PayAppDO.version == version,
            )
            == 1
        )

    async def update_status(self, identifier: int, version: int, status: int) -> bool:
        return (
            await self.update_by_condition(
                {"status": status, "version": version + 1},
                PayAppDO.id == identifier,
                PayAppDO.version == version,
            )
            == 1
        )

    async def registered(self) -> list[PayAppDO]:
        stmt = select(PayAppDO).order_by(PayAppDO.id)
        return list((await self.read_from_primary(stmt)).scalars())
