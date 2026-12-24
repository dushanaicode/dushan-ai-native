from __future__ import annotations

from sqlalchemy import select

from framework.starter_di.public import mapper
from module_pay.dal.dataobject.pay_channel_do import PayChannelDO
from module_pay.dal.mapper.pay_mapper import PayMapper


@mapper()
class PayChannelMapper(PayMapper[PayChannelDO]):
    def __init__(self) -> None:
        super().__init__(PayChannelDO)

    async def by_product(
        self, app_id: int, product: str, *, lock: bool = False
    ) -> PayChannelDO | None:
        return await self.find(
            PayChannelDO.app_id == app_id, PayChannelDO.product == product, lock=lock
        )

    async def rotate(
        self,
        identifier: int,
        version: int,
        *,
        merchant_no: str,
        gateway_app_id: str,
        credential_ref: str,
    ) -> bool:
        return (
            await self.update_by_condition(
                {"credential_ref": credential_ref, "version": version + 1},
                PayChannelDO.id == identifier,
                PayChannelDO.version == version,
                PayChannelDO.merchant_no == merchant_no,
                PayChannelDO.gateway_app_id == gateway_app_id,
            )
            == 1
        )

    async def bindings(self, app_id: int, *, lock: bool = False) -> list[PayChannelDO]:
        stmt = select(PayChannelDO).where(PayChannelDO.app_id == app_id).order_by(PayChannelDO.id)
        if lock:
            stmt = stmt.with_for_update().execution_options(populate_existing=True)
            return list((await self.execute(stmt)).scalars())
        return list((await self.read_from_primary(stmt)).scalars())

    async def update_status(self, identifier: int, version: int, status: int) -> bool:
        return (
            await self.update_by_condition(
                {"status": status, "version": version + 1},
                PayChannelDO.id == identifier,
                PayChannelDO.version == version,
            )
            == 1
        )

    async def registered(self) -> list[PayChannelDO]:
        stmt = select(PayChannelDO).order_by(PayChannelDO.id)
        return list((await self.read_from_primary(stmt)).scalars())
