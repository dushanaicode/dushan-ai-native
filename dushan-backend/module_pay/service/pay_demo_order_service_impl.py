from typing import override

from framework.common.exception import ServiceException
from framework.starter_database.exception.transaction_outcome import TransactionOutcome
from framework.starter_database.public import DatabaseErrorCodes, DatabaseException
from framework.starter_di.public import Inject, service
from module_member.api.user.member_user_api import MemberUserApi
from module_pay.api.order.pay_order_api import PayOrderApi
from module_pay.api.refund.pay_refund_api import PayRefundApi
from module_pay.controller.admin.demo_order.vo.pay_demo_order_create_req_vo import (
    PayDemoOrderCreateReqVO,
)
from module_pay.controller.admin.demo_order.vo.pay_demo_order_mock_pay_req_vo import (
    PayDemoOrderMockPayReqVO,
)
from module_pay.controller.admin.demo_order.vo.pay_demo_order_page_req_vo import (
    PayDemoOrderPageReqVO,
)
from module_pay.controller.admin.demo_order.vo.pay_demo_order_refund_req_vo import (
    PayDemoOrderRefundReqVO,
)
from module_pay.controller.admin.demo_order.vo.pay_demo_order_resp_vo import PayDemoOrderRespVO
from module_pay.controller.admin.refund.vo.pay_refund_summary_resp_vo import PayRefundSummaryRespVO
from module_pay.controller.app.order.vo.pay_page_resp_vo import PayPageRespVO
from module_pay.dal.dataobject.pay_attempt_do import PayAttemptDO
from module_pay.dal.dataobject.pay_demo_order_do import PayDemoOrderDO
from module_pay.dal.dataobject.pay_order_do import PayOrderDO
from module_pay.definitions.constants.error_code_constants import ErrorCodeConstants as Errors
from module_pay.definitions.constants.pay_permissions import PayPermissions as Perm
from module_pay.definitions.enums.product_enum import Product
from module_pay.service.pay_demo_order_service import PayDemoOrderService
from module_pay.service.pay_ledger_service import PayLedgerService
from module_pay.service.pay_order_service import PayOrderService
from module_pay.service.pay_refund_service import PayRefundService


@service(interface=PayDemoOrderService)
class PayDemoOrderServiceImpl(PayDemoOrderService):
    ledger: PayLedgerService = Inject()
    members: MemberUserApi = Inject()
    orders: PayOrderApi = Inject()
    refunds: PayRefundApi = Inject()
    pay_orders: PayOrderService = Inject()

    async def _permissions(self) -> tuple[bool, bool]:
        auth = self.ledger.auth
        return (
            self.ledger.mock_enabled()
            and await auth.has_permissions(Perm.DEMO_ORDER_QUERY, Perm.DEMO_ORDER_MOCK_PAY),
            await auth.has_permissions(
                Perm.DEMO_ORDER_QUERY, Perm.REFUND_QUERY, Perm.REFUND_CREATE
            ),
        )

    def _snapshot(
        self,
        demo: PayDemoOrderDO,
        nickname: str | None,
        order: PayOrderDO,
        current: PayAttemptDO | None,
        product: Product | None,
        refund_id: int | None,
        mark: bool,
        refund: bool,
    ) -> PayDemoOrderRespVO:
        ledger = self.ledger
        ledger.check_demo(order, demo)
        return PayDemoOrderRespVO(
            id=demo.id,
            member_id=demo.member_id,
            member_nickname=nickname,
            title=demo.title,
            amount_fen=demo.amount_fen,
            pay_order_id=order.id,
            paid=demo.paid,
            refunded=demo.refunded,
            version=demo.version,
            create_time=demo.create_time,
            order_state=order.state,
            order_version=order.version,
            attempt_id=None if current is None else current.id,
            product=product,
            review_required=order.review_code is not None,
            refund_id=refund_id,
            can_mock_pay=mark
            and product == Product.MOCK
            and order.state == "OPEN"
            and order.review_code is None
            and not demo.paid
            and current.state == "WAITING"
            and current.expires_at > ledger.now(),
            can_refund=refund
            and demo.paid
            and not demo.refunded
            and order.review_code is None
            and order.state == "PAID"
            and refund_id is None,
        )

    @override
    async def page(self, req: PayDemoOrderPageReqVO) -> PayPageRespVO[PayDemoOrderRespVO]:
        permissions = await self._permissions()
        page = await self.ledger.page(
            self.ledger.demos,
            req,
            (PayDemoOrderDO.member_id, req.member_id),
            (PayDemoOrderDO.pay_order_id, req.pay_order_id),
            (PayDemoOrderDO.paid, req.paid),
            (PayDemoOrderDO.refunded, req.refunded),
            period=req.create_time,
        )
        facts = await self.ledger.snapshots(
            [row.pay_order_id for row in page.items], member_id=None
        )
        nicknames = await self._nicknames({row.member_id for row in page.items})
        return PayPageRespVO[PayDemoOrderRespVO](
            items=[
                self._snapshot(
                    row, nicknames.get(row.member_id), *facts[row.pay_order_id], *permissions
                )
                for row in page.items
            ],
            total=page.total,
        )

    @override
    async def get(self, identifier: int) -> PayDemoOrderRespVO:
        demo = self.ledger.require(await self.ledger.demos.by_id(identifier))
        facts = await self.ledger.snapshots([demo.pay_order_id], member_id=None)
        nicknames = await self._nicknames({demo.member_id})
        return self._snapshot(
            demo,
            nicknames.get(demo.member_id),
            *facts[demo.pay_order_id],
            *await self._permissions(),
        )

    async def _nicknames(self, ids: set[int]) -> dict[int, str | None]:
        # 注销后会员不再出现在公开映射中。
        users = await self.members.get_user_map(ids)
        return {key: user.nickname for key, user in users.items()}

    @override
    async def create(self, req: PayDemoOrderCreateReqVO) -> PayDemoOrderRespVO:
        ledger = self.ledger
        account = await ledger.admin(Perm.DEMO_ORDER_QUERY, Perm.DEMO_ORDER_CREATE)
        app = ledger.require(await ledger.apps.by_code("DEMO"))
        try:
            async with ledger.db.transaction():
                order = await self.orders.create_order(
                    "DEMO", req.request_key, req.member_id, req.title, req.amount_fen, "CNY"
                )
                demo = await ledger.demos.by_order(order.order_id, lock=True)
                if demo is None:
                    demo = await ledger.demos.insert(
                        PayDemoOrderDO(
                            pay_order_id=order.order_id,
                            member_id=req.member_id,
                            title=req.title,
                            amount_fen=req.amount_fen,
                        )
                    )
                identifier = demo.id
        except DatabaseException as exc:
            if exc.error_code is not DatabaseErrorCodes.UNIQUE_VIOLATION and exc.outcome not in (
                TransactionOutcome.COMMITTED,
                TransactionOutcome.UNKNOWN,
            ):
                raise
            # 仅在建单事务退出后按原键核对，不能把其他唯一冲突当作成功。
            row = await ledger.orders.by_business(app.id, req.request_key)
            if row is None:
                if exc.outcome in (TransactionOutcome.NOT_EXECUTED, TransactionOutcome.ROLLED_BACK):
                    raise
                raise ServiceException(Errors.RESULT_UNKNOWN) from None
            if (row.creator, row.member_id, row.subject, row.amount_fen, row.currency) != (
                account,
                req.member_id,
                req.title,
                req.amount_fen,
                "CNY",
            ):
                raise ServiceException(Errors.KEY_CONFLICT) from None
            demo = await ledger.demos.by_order(row.id)
            if demo is None:
                raise ServiceException(Errors.RESULT_UNKNOWN) from None
            identifier = demo.id
        return await self.get(identifier)

    @override
    async def refund(self, req: PayDemoOrderRefundReqVO) -> PayRefundSummaryRespVO:
        ledger = self.ledger
        await ledger.admin(Perm.DEMO_ORDER_QUERY, Perm.REFUND_QUERY, Perm.REFUND_CREATE)
        demo = ledger.require(await ledger.demos.by_id(req.id))
        order = await ledger.order(demo.pay_order_id)
        ledger.check_demo(order, demo)
        previous = await ledger.refunds.by_business(order.app_id, req.biz_refund_no)
        if previous is not None:
            if await ledger.refund_order_id(previous) != order.id:
                raise ServiceException(Errors.KEY_CONFLICT)
            amount = previous.amount_fen
        else:
            _, receipt = await ledger.paid(order)
            amount = receipt.amount_fen
        token = PayRefundService.demo_request.set(req)
        try:
            result = await self.refunds.create_refund(
                "DEMO", order.id, req.biz_refund_no, amount, req.reason_code, req.order_version
            )
        finally:
            PayRefundService.demo_request.reset(token)
        app = ledger.require(await ledger.apps.by_id(order.app_id))
        nicknames = await self._nicknames({order.member_id})
        return PayRefundSummaryRespVO(
            id=result.id,
            order_id=result.order_id,
            biz_refund_no=result.biz_refund_no,
            amount_fen=result.amount_fen,
            currency=result.currency,
            state=result.state,
            refunded_at=result.refunded_at,
            version=result.version,
            app_name=app.name,
            member_nickname=nicknames.get(order.member_id),
        )

    @override
    async def mock_pay(self, req: PayDemoOrderMockPayReqVO) -> PayDemoOrderRespVO:
        await self.pay_orders.mock_pay(req)
        return await self.get(req.id)
