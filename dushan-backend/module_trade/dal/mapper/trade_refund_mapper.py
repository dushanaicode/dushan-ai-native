from __future__ import annotations

from collections.abc import Collection

from sqlalchemy import and_, case, func, select

from framework.common.page import PageResult
from framework.starter_database.public import BaseMapper
from framework.starter_di.public import mapper
from module_trade.controller.vo.trade_req_vo import RefundPageReqVO
from module_trade.dal.dataobject.trade_order_do import TradeOrderDO
from module_trade.dal.dataobject.trade_order_log_do import TradeOrderLogDO
from module_trade.dal.dataobject.trade_refund_do import TradeRefundDO


@mapper()
class TradeRefundMapper(BaseMapper[TradeRefundDO]):
    def __init__(self) -> None:
        super().__init__(TradeRefundDO)

    async def with_order(self, identifier: int) -> tuple[TradeRefundDO, TradeOrderDO] | None:
        # 申请与订单共用一个读取时点，后续用该订单版本复核整个详情。
        stmt = (
            select(self.model, TradeOrderDO)
            .join(TradeOrderDO, TradeOrderDO.id == self.model.order_id)
            .where(self.model.id == identifier)
        )
        return (await self.read_from_primary(stmt)).tuples().one_or_none()

    @staticmethod
    def _applications():
        # 活动或成功申请唯一。驳回历史以 APPLY 在订单内的版本为序，与节点时钟无关。
        row, log = TradeRefundDO, TradeOrderLogDO
        applied = and_(log.order_id == row.order_id, log.refund_id == row.id, log.action == "APPLY")
        priority = (case((row.live_key == 1, 0), else_=1), log.order_version.desc())
        return select(row).outerjoin(log, applied), priority

    async def history(self, order_id: int) -> list[TradeRefundDO]:
        stmt, priority = self._applications()
        stmt = stmt.where(self.model.order_id == order_id).order_by(*priority)
        return list((await self.read_from_primary(stmt)).scalars())

    async def latest_states(self, order_ids: Collection[int]) -> dict[int, str]:
        row = self.model
        stmt, priority = self._applications()
        ranked = (
            stmt.with_only_columns(
                row.order_id,
                row.state,
                func.row_number()
                .over(partition_by=row.order_id, order_by=priority)
                .label("position"),
            )
            .where(row.order_id.in_(order_ids))
            .subquery()
        )
        stmt = select(ranked.c.order_id, ranked.c.state).where(ranked.c.position == 1)
        return dict((await self.read_from_primary(stmt)).tuples().all())

    async def page(self, req: RefundPageReqVO) -> PageResult[TradeRefundDO]:
        row = self.model
        stmt = select(row)
        if req.order_no is not None:
            stmt = stmt.join(TradeOrderDO, TradeOrderDO.id == row.order_id).where(
                TradeOrderDO.order_no == req.order_no
            )
        if req.biz_refund_no is not None:
            stmt = stmt.where(row.biz_refund_no == req.biz_refund_no)
        if req.state is not None:
            stmt = stmt.where(row.state == req.state)
        if req.create_time is not None:
            stmt = stmt.where(row.create_time.between(*req.create_time))
        stmt = stmt.order_by(row.create_time.desc(), row.id.desc())
        async with self.session_provider.read_session(force_primary=True) as session:
            return await self.paginator.paginate_query(session, stmt, req)

    async def latest(self, order_id: int) -> TradeRefundDO | None:
        stmt, priority = self._applications()
        stmt = (
            stmt.where(self.model.order_id == order_id)
            .order_by(*priority)
            .limit(1)
            .with_for_update(of=TradeRefundDO)
            .execution_options(populate_existing=True)
        )
        # 联表锁读须显式加入当前写事务，BaseMapper.execute 只自动识别单表。
        async with self._get_session_scope(for_write=True) as session:
            return (await session.execute(stmt)).scalar_one_or_none()

    async def by_number(self, key: str) -> TradeRefundDO | None:
        stmt = (
            select(self.model)
            .where(self.model.biz_refund_no == key)
            .with_for_update()
            .execution_options(populate_existing=True)
        )
        return (await self.execute(stmt)).scalar_one_or_none()

    async def change(self, refund: TradeRefundDO, state: str, **values: object) -> int:
        row = self.model
        return await self.update_by_condition(
            dict(values, state=state, version=refund.version + 1),
            row.id == refund.id,
            row.order_id == refund.order_id,
            row.version == refund.version,
            row.state == refund.state,
        )
