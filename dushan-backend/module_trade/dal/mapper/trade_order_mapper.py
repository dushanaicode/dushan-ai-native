from __future__ import annotations

from collections.abc import Collection
from datetime import datetime

from sqlalchemy import case, or_, select

from framework.common.page import PageResult
from framework.starter_database.public import BaseMapper
from framework.starter_di.public import mapper
from module_trade.controller.vo.trade_req_vo import AdminOrderPageReqVO, MemberOrderPageReqVO
from module_trade.dal.dataobject.trade_order_do import TradeOrderDO
from module_trade.definitions.constants.trade_job_constants import SCAN_BATCH_SIZE


@mapper()
class TradeOrderMapper(BaseMapper[TradeOrderDO]):
    def __init__(self) -> None:
        super().__init__(TradeOrderDO)

    async def by_member(self, identifier: int, member_id: int) -> TradeOrderDO | None:
        row = self.model
        stmt = select(row).where(row.id == identifier, row.member_id == member_id)
        return (await self.read_from_primary(stmt)).scalar_one_or_none()

    async def by_id(self, identifier: int) -> TradeOrderDO | None:
        stmt = select(self.model).where(self.model.id == identifier)
        return (await self.read_from_primary(stmt)).scalar_one_or_none()

    async def has_version(self, identifier: int, version: int, member_id: int | None) -> bool:
        row = self.model
        stmt = select(row.id).where(row.id == identifier, row.version == version)
        # 会员详情复核仍按本人限域，管理端按已鉴权的订单查询。
        if member_id is not None:
            stmt = stmt.where(row.member_id == member_id)
        return (await self.read_from_primary(stmt)).scalar_one_or_none() is not None

    async def by_ids(self, ids: Collection[int]) -> dict[int, TradeOrderDO]:
        stmt = select(self.model).where(self.model.id.in_(ids))
        return {row.id: row for row in (await self.read_from_primary(stmt)).scalars()}

    async def member_page(
        self, req: MemberOrderPageReqVO, member_id: int
    ) -> PageResult[TradeOrderDO]:
        return await self._page(req, select(self.model).where(self.model.member_id == member_id))

    async def admin_page(self, req: AdminOrderPageReqVO) -> PageResult[TradeOrderDO]:
        row = self.model
        stmt = select(row)
        if req.member_id is not None:
            stmt = stmt.where(row.member_id == int(req.member_id))
        if req.pay_order_id is not None:
            stmt = stmt.where(row.pay_order_id == int(req.pay_order_id))
        if req.fulfillment_type is not None:
            stmt = stmt.where(row.fulfillment_type == req.fulfillment_type)
        if req.create_time is not None:
            stmt = stmt.where(row.create_time.between(*req.create_time))
        return await self._page(req, stmt)

    async def _page(self, req: MemberOrderPageReqVO, stmt) -> PageResult[TradeOrderDO]:
        row = self.model
        if req.order_no is not None:
            stmt = stmt.where(row.order_no == req.order_no)
        if req.state is not None:
            stmt = stmt.where(row.state == req.state)
        stmt = stmt.order_by(row.create_time.desc(), row.id.desc())
        async with self.session_provider.read_session(force_primary=True) as session:
            return await self.paginator.paginate_query(session, stmt, req)

    async def by_number(self, order_no: str) -> TradeOrderDO | None:
        stmt = select(self.model).where(self.model.order_no == order_no)
        return (await self.read_from_primary(stmt)).scalar_one_or_none()

    async def lock(self, pay_order_id: int) -> TradeOrderDO | None:
        if not self.session_provider.in_transaction():
            raise RuntimeError("trade.lock.transaction_required")
        stmt = (
            select(self.model)
            .where(self.model.pay_order_id == pay_order_id)
            .with_for_update()
            .execution_options(populate_existing=True)
        )
        return (await self.execute(stmt)).scalar_one_or_none()

    async def due(self, now: datetime, shipped_before: datetime | None) -> list[TradeOrderDO]:
        row = self.model
        stmt = select(row)
        if shipped_before is None:
            condition = (row.state == "WAIT_PAY") & (row.next_check_at <= now)
        else:
            # 优先处理尚未按缩短后的期限核对的单，避免每个整点都被已顺延的单占满批次。
            early = (row.shipped_at <= shipped_before) & (row.auto_receive_at > now)
            condition = (row.state == "SHIPPED") & or_(row.next_check_at <= now, early)
            stmt = stmt.order_by(case((early, 0), else_=1))
        stmt = stmt.where(condition).order_by(row.next_check_at, row.id).limit(SCAN_BATCH_SIZE)
        return list((await self.read_from_primary(stmt)).scalars())

    async def change(self, order: TradeOrderDO, **values: object) -> int:
        row = self.model
        return await self.update_by_condition(
            values,
            row.id == order.id,
            row.version == order.version,
            row.state == order.state,
            row.next_check_at == order.next_check_at,
        )
