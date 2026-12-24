from __future__ import annotations

from sqlalchemy import select

from framework.starter_di.public import mapper
from module_pay.dal.dataobject.pay_receipt_do import PayReceiptDO
from module_pay.dal.mapper.pay_mapper import PayMapper


@mapper()
class PayReceiptMapper(PayMapper[PayReceiptDO]):
    def __init__(self) -> None:
        super().__init__(PayReceiptDO)

    async def by_trade(
        self, provider: str, merchant_no: str, trade_no: str, *, lock: bool = False
    ) -> PayReceiptDO | None:
        return await self.find(
            PayReceiptDO.provider == provider,
            PayReceiptDO.merchant_no == merchant_no,
            PayReceiptDO.trade_no == trade_no,
            lock=lock,
        )

    async def for_attempt(self, attempt_id: int) -> list[PayReceiptDO]:
        stmt = (
            select(PayReceiptDO)
            .where(PayReceiptDO.attempt_id == attempt_id)
            .order_by(PayReceiptDO.id)
        )
        return list((await self.read_from_primary(stmt)).scalars())
