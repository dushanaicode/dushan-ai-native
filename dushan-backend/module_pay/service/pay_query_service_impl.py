from typing import override

from sqlalchemy import select

from framework.common.exception import ServiceException
from framework.starter_di.public import Inject, service
from module_member.api.user.member_user_api import MemberUserApi
from module_pay.controller.admin.notice.vo.pay_notice_detail_resp_vo import PayNoticeDetailRespVO
from module_pay.controller.admin.notice.vo.pay_notice_page_req_vo import PayNoticePageReqVO
from module_pay.controller.admin.notice.vo.pay_notice_resp_vo import PayNoticeRespVO
from module_pay.controller.admin.order.vo.pay_attempt_resp_vo import PayAttemptRespVO
from module_pay.controller.admin.order.vo.pay_order_detail_resp_vo import PayOrderDetailRespVO
from module_pay.controller.admin.order.vo.pay_order_page_req_vo import PayOrderPageReqVO
from module_pay.controller.admin.order.vo.pay_order_summary_resp_vo import PayOrderSummaryRespVO
from module_pay.controller.admin.refund.vo.pay_refund_detail_resp_vo import PayRefundDetailRespVO
from module_pay.controller.admin.refund.vo.pay_refund_page_req_vo import PayRefundPageReqVO
from module_pay.controller.admin.refund.vo.pay_refund_summary_resp_vo import PayRefundSummaryRespVO
from module_pay.controller.app.order.vo.pay_order_resp_vo import PayOrderRespVO
from module_pay.controller.app.order.vo.pay_page_req_vo import PayPageReqVO
from module_pay.controller.app.order.vo.pay_page_resp_vo import PayPageRespVO
from module_pay.controller.app.refund.vo.pay_refund_resp_vo import PayRefundRespVO
from module_pay.dal.dataobject.pay_attempt_do import PayAttemptDO
from module_pay.dal.dataobject.pay_channel_do import PayChannelDO
from module_pay.dal.dataobject.pay_notice_do import PayNoticeDO
from module_pay.dal.dataobject.pay_order_do import PayOrderDO
from module_pay.dal.dataobject.pay_receipt_do import PayReceiptDO
from module_pay.dal.dataobject.pay_refund_do import PayRefundDO
from module_pay.definitions.constants.error_code_constants import ErrorCodeConstants as Errors
from module_pay.definitions.enums.product_enum import Product
from module_pay.service.pay_ledger_service import PayLedgerService
from module_pay.service.pay_order_service import PayOrderService
from module_pay.service.pay_query_service import PayQueryService


@service(interface=PayQueryService)
class PayQueryServiceImpl(PayQueryService):
    ledger: PayLedgerService = Inject()
    members: MemberUserApi = Inject()
    orders: PayOrderService = Inject()

    @override
    async def member_page(self, req: PayPageReqVO) -> PayPageRespVO[PayOrderRespVO]:
        member = int(self.ledger.account("member"))
        page = await self.ledger.orders.open_page(member, req)
        items = await self._member_views([row.id for row in page.items], member)
        return PayPageRespVO[PayOrderRespVO](
            items=[row for row in items if row.state == "OPEN"], total=page.total
        )

    @override
    async def member_order(self, identifier: int) -> PayOrderRespVO:
        member = int(self.ledger.account("member"))
        (item,) = await self._member_views([identifier], member)
        return item

    async def _member_views(self, identifiers: list[int], member: int) -> list[PayOrderRespVO]:
        if not identifiers:
            return []
        ledger = self.ledger
        facts = await ledger.snapshots(identifiers, member_id=member)
        if len(facts) != len(identifiers):
            raise ServiceException(Errors.NOT_FOUND)
        channels = {}
        for app_id in {row.app_id for row, *_ in facts.values()}:
            app = ledger.require(await ledger.apps.by_id(app_id))
            channels[app_id] = await ledger.channels.bindings(app.id) if app.status == 1 else []
        views = []
        for key in identifiers:
            order, last, product, refund_id = facts[key]
            views.append(self._member_view(order, last, product, refund_id, channels[order.app_id]))
        return views

    def _member_view(
        self,
        order: PayOrderDO,
        last: PayAttemptDO | None,
        product: Product | None,
        refund_id: int | None,
        channels: list[PayChannelDO],
    ) -> PayOrderRespVO:
        ledger = self.ledger
        products = []
        active = order.state == "OPEN" and order.review_code is None
        if (
            active
            and order.expires_at > ledger.now()
            and (last is None or last.state in ("CLOSED", "FAILED"))
        ):
            products = [
                channel.product for channel in channels if self.orders.eligible(order, channel)
            ]
        return PayOrderRespVO(
            id=order.id,
            subject=order.subject,
            amount_fen=order.amount_fen,
            currency=order.currency,
            state=order.state,
            expires_at=order.expires_at,
            paid_at=order.paid_at,
            version=order.version,
            products=products,
            attempt_id=None if last is None else last.id,
            attempt_state=None if last is None else last.state,
            product=product,
            can_submit=bool(products),
            can_close=active,
            review_required=order.review_code is not None,
            refund_id=refund_id,
        )

    @override
    async def member_refund(self, identifier: int) -> PayRefundRespVO:
        ledger = self.ledger
        member = int(ledger.account("member"))
        row = ledger.require(await ledger.refunds.by_member(identifier, member))
        order = await ledger.order(await ledger.refund_order_id(row), member_id=member)
        return PayRefundRespVO(
            id=row.id,
            order_id=order.id,
            amount_fen=row.amount_fen,
            currency=order.currency,
            state=row.state,
            refunded_at=row.refunded_at,
        )

    async def _names(
        self, orders: list[PayOrderDO]
    ) -> tuple[dict[int, str], dict[int, str | None]]:
        apps = await self.ledger.apps.names({row.app_id for row in orders})
        members = await self.members.get_user_map({row.member_id for row in orders})
        # 注销的会员不在公开映射中，历史订单仍可查看。
        return apps, {key: user.nickname for key, user in members.items()}

    @staticmethod
    def _summary(row: PayOrderDO, app_name: str, nickname: str | None) -> PayOrderSummaryRespVO:
        return PayOrderSummaryRespVO(
            id=row.id,
            app_id=row.app_id,
            app_name=app_name,
            biz_no=row.biz_no,
            member_id=row.member_id,
            member_nickname=nickname,
            subject=row.subject,
            amount_fen=row.amount_fen,
            currency=row.currency,
            state=row.state,
            expires_at=row.expires_at,
            attempt_count=row.attempt_count,
            paid_seq=row.paid_seq,
            paid_at=row.paid_at,
            closed_at=row.closed_at,
            review_required=row.review_code is not None,
            version=row.version,
            create_time=row.create_time,
        )

    @override
    async def order_page(self, req: PayOrderPageReqVO) -> PayPageRespVO[PayOrderSummaryRespVO]:
        where = []
        if req.out_trade_no is not None:
            where.append(
                PayOrderDO.id.in_(
                    select(PayAttemptDO.order_id).where(
                        PayAttemptDO.out_trade_no == req.out_trade_no
                    )
                )
            )
        if req.review_required is not None:
            where.append(
                PayOrderDO.review_code.is_not(None)
                if req.review_required
                else PayOrderDO.review_code.is_(None)
            )
        page = await self.ledger.page(
            self.ledger.orders,
            req,
            (PayOrderDO.app_id, req.app_id),
            (PayOrderDO.biz_no, req.biz_no),
            (PayOrderDO.state, req.state),
            where=where,
            period=req.create_time,
        )
        apps, nicknames = await self._names(page.items)
        return PayPageRespVO[PayOrderSummaryRespVO](
            items=[
                self._summary(row, apps[row.app_id], nicknames.get(row.member_id))
                for row in page.items
            ],
            total=page.total,
        )

    @override
    async def order(self, identifier: int) -> PayOrderDetailRespVO:
        ledger = self.ledger
        order = await ledger.order(identifier)
        attempts = await ledger.attempts.for_order(identifier)
        products = {
            channel.id: channel.product for channel in await ledger.channels.bindings(order.app_id)
        }
        timeline = [
            PayAttemptRespVO(
                id=row.id,
                seq_no=row.seq_no,
                channel_id=row.channel_id,
                product=products[row.channel_id],
                out_trade_no=row.out_trade_no,
                state=row.state,
                expires_at=row.expires_at,
                next_check_at=row.next_check_at,
                check_count=row.check_count,
                last_code=row.last_code,
                version=row.version,
                create_time=row.create_time,
            )
            for row in attempts
        ]
        receipts = await ledger.receipts.read_from_primary(
            select(PayReceiptDO)
            .where(PayReceiptDO.attempt_id.in_([row.id for row in attempts]))
            .order_by(PayReceiptDO.id)
        )
        refund = await ledger.refund_for(order)
        apps, nicknames = await self._names([order])
        app_name = apps[order.app_id]
        nickname = nicknames.get(order.member_id)
        summary = (
            None
            if refund is None
            else PayRefundSummaryRespVO.model_validate(
                self._refund(refund, order, app_name, nickname)
            )
        )
        return PayOrderDetailRespVO(
            **self._summary(order, app_name, nickname).model_dump(),
            attempts=timeline,
            receipts=list(receipts.scalars()),
            refund=summary,
            review_code=order.review_code,
        )

    @staticmethod
    def _refund(
        row: PayRefundDO, order: PayOrderDO, app_name: str, nickname: str | None
    ) -> PayRefundDetailRespVO:
        return PayRefundDetailRespVO(
            id=row.id,
            order_id=order.id,
            member_id=order.member_id,
            member_nickname=nickname,
            app_name=app_name,
            amount_fen=row.amount_fen,
            currency="CNY",
            state=row.state,
            refunded_at=row.refunded_at,
            biz_refund_no=row.biz_refund_no,
            version=row.version,
            app_id=row.app_id,
            receipt_id=row.receipt_id,
            out_refund_no=row.out_refund_no,
            reason_code=row.reason_code,
            channel_refund_no=row.channel_refund_no,
            next_check_at=row.next_check_at,
            check_count=row.check_count,
            last_code=row.last_code,
            create_time=row.create_time,
        )

    @override
    async def refund(self, identifier: int) -> PayRefundDetailRespVO:
        row = self.ledger.require(await self.ledger.refunds.by_id(identifier))
        (detail,) = await self._refund_views([row])
        return detail

    @override
    async def refund_page(self, req: PayRefundPageReqVO) -> PayPageRespVO[PayRefundDetailRespVO]:
        where = []
        if req.order_id is not None:
            where.append(
                PayRefundDO.receipt_id.in_(
                    select(PayReceiptDO.id)
                    .join(PayAttemptDO, PayReceiptDO.attempt_id == PayAttemptDO.id)
                    .where(PayAttemptDO.order_id == req.order_id)
                )
            )
        page = await self.ledger.page(
            self.ledger.refunds,
            req,
            (PayRefundDO.biz_refund_no, req.biz_refund_no),
            (PayRefundDO.out_refund_no, req.out_refund_no),
            (PayRefundDO.state, req.state),
            where=where,
            period=req.create_time,
        )
        return PayPageRespVO[PayRefundDetailRespVO](
            items=await self._refund_views(page.items), total=page.total
        )

    async def _refund_views(self, rows: list[PayRefundDO]) -> list[PayRefundDetailRespVO]:
        if not rows:
            return []
        result = await self.ledger.receipts.read_from_primary(
            select(PayReceiptDO.id, PayOrderDO)
            .join_from(PayReceiptDO, PayAttemptDO, PayReceiptDO.attempt_id == PayAttemptDO.id)
            .join(PayOrderDO, PayAttemptDO.order_id == PayOrderDO.id)
            .where(PayReceiptDO.id.in_([row.receipt_id for row in rows]))
        )
        orders = dict(result.all())
        apps, nicknames = await self._names(list(orders.values()))
        items = []
        for row in rows:
            order = orders[row.receipt_id]
            items.append(self._refund(row, order, apps[row.app_id], nicknames.get(order.member_id)))
        return items

    @staticmethod
    def _notice(row: PayNoticeDO, biz_no: str) -> PayNoticeRespVO:
        return PayNoticeRespVO(
            id=row.id,
            event_no=row.event_no,
            order_id=row.order_id,
            biz_no=biz_no,
            refund_id=row.refund_id,
            event_type=row.event_type,
            state=row.state,
            attempts=row.attempts,
            next_at=row.next_at,
            last_code=row.last_code,
            done_at=row.done_at,
            version=row.version,
            create_time=row.create_time,
        )

    @override
    async def notice(self, identifier: int) -> PayNoticeRespVO:
        row = self.ledger.require(await self.ledger.notices.by_id(identifier))
        return self._notice(row, (await self.ledger.order(row.order_id)).biz_no)

    @override
    async def notice_detail(self, identifier: int) -> PayNoticeDetailRespVO:
        notice = await self.notice(identifier)
        return PayNoticeDetailRespVO(
            **notice.model_dump(), logs=await self.ledger.logs.for_notice(identifier)
        )

    @override
    async def notice_page(self, req: PayNoticePageReqVO) -> PayPageRespVO[PayNoticeRespVO]:
        where = []
        if req.biz_no is not None:
            where.append(
                PayNoticeDO.order_id.in_(
                    select(PayOrderDO.id).where(PayOrderDO.biz_no == req.biz_no)
                )
            )
        page = await self.ledger.page(
            self.ledger.notices,
            req,
            (PayNoticeDO.event_no, req.event_no),
            (PayNoticeDO.event_type, req.event_type),
            (PayNoticeDO.state, req.state),
            where=where,
            period=req.create_time,
        )
        ids = await self.ledger.orders.read_from_primary(
            select(PayOrderDO.id, PayOrderDO.biz_no).where(
                PayOrderDO.id.in_([row.order_id for row in page.items])
            )
        )
        orders = dict(ids.all())
        return PayPageRespVO[PayNoticeRespVO](
            items=[self._notice(row, orders[row.order_id]) for row in page.items], total=page.total
        )
