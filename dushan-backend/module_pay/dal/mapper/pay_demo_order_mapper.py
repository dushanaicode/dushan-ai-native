from __future__ import annotations

from framework.starter_di.public import mapper
from module_pay.dal.dataobject.pay_demo_order_do import PayDemoOrderDO
from module_pay.dal.mapper.pay_mapper import PayMapper


@mapper()
class PayDemoOrderMapper(PayMapper[PayDemoOrderDO]):
    def __init__(self) -> None:
        super().__init__(PayDemoOrderDO)

    async def by_order(self, pay_order_id: int, *, lock: bool = False) -> PayDemoOrderDO | None:
        return await self.find(PayDemoOrderDO.pay_order_id == pay_order_id, lock=lock)

    async def mark_paid(self, pay_order_id: int, version: int) -> bool:
        return (
            await self.update_by_condition(
                {"paid": True, "version": version + 1},
                PayDemoOrderDO.pay_order_id == pay_order_id,
                PayDemoOrderDO.version == version,
                PayDemoOrderDO.paid.is_(False),
                PayDemoOrderDO.refunded.is_(False),
            )
            == 1
        )

    async def mark_refunded(self, pay_order_id: int, version: int) -> bool:
        return (
            await self.update_by_condition(
                {"refunded": True, "version": version + 1},
                PayDemoOrderDO.pay_order_id == pay_order_id,
                PayDemoOrderDO.version == version,
                PayDemoOrderDO.paid.is_(True),
                PayDemoOrderDO.refunded.is_(False),
            )
            == 1
        )
