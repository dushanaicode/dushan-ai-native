from sqlalchemy import select

from framework.starter_database.public import BaseMapper
from framework.starter_di.public import mapper
from module_trade.dal.dataobject.trade_order_log_do import TradeOrderLogDO


@mapper()
class TradeOrderLogMapper(BaseMapper[TradeOrderLogDO]):
    def __init__(self) -> None:
        super().__init__(TradeOrderLogDO)

    async def timeline(self, order_id: int) -> list[TradeOrderLogDO]:
        row = self.model
        stmt = select(row).where(row.order_id == order_id).order_by(row.order_version)
        return list((await self.read_from_primary(stmt)).scalars())

    async def action(
        self, order_id: int, action: str, refund_id: int | None = None
    ) -> TradeOrderLogDO | None:
        row = self.model
        stmt = (
            select(row)
            .where(row.order_id == order_id, row.action == action, row.refund_id == refund_id)
            .with_for_update()
        )
        return (await self.execute(stmt)).scalar_one_or_none()

    async def by_event(self, event_no: str) -> TradeOrderLogDO | None:
        stmt = select(self.model).where(self.model.event_no == event_no).with_for_update()
        return (await self.execute(stmt)).scalar_one_or_none()

    async def at_version(self, order_id: int, version: int) -> TradeOrderLogDO | None:
        row = self.model
        stmt = (
            select(row)
            .where(row.order_id == order_id, row.order_version == version)
            .with_for_update()
        )
        return (await self.execute(stmt)).scalar_one_or_none()
