import re
from datetime import UTC, datetime
from typing import override

from framework.common.exception import GlobalErrorCodeConstants, ServiceException
from framework.starter_di.public import Inject, service
from framework.starter_security.public import (
    SecurityContext,
    SecurityErrorCodes,
    SecurityException,
    SecurityRealm,
    SecurityService,
)
from module_infra.api.config.config_api import ConfigApi
from module_member.api.user.member_user_api import MemberUserApi
from module_pay.api.order.pay_order_api import PayOrderApi
from module_pay.api.refund.dto.pay_refund_resp_dto import PayRefundRespDTO
from module_pay.api.refund.pay_refund_api import PayRefundApi
from module_system.api.user.admin_user_api import AdminUserApi
from module_trade.controller.vo.trade_req_vo import (
    AdminOrderPageReqVO,
    MemberOrderPageReqVO,
    RefundPageReqVO,
)
from module_trade.controller.vo.trade_resp_vo import (
    AdminOrderDetailRespVO,
    AdminOrderPageRespVO,
    MemberOrderDetailRespVO,
    MemberOrderPageRespVO,
    RefundDetailRespVO,
    RefundPageRespVO,
)
from module_trade.convert import trade_convert as view
from module_trade.dal.dataobject.trade_order_do import TradeOrderDO
from module_trade.dal.dataobject.trade_refund_do import TradeRefundDO
from module_trade.dal.mapper.trade_order_log_mapper import TradeOrderLogMapper
from module_trade.dal.mapper.trade_order_mapper import TradeOrderMapper
from module_trade.dal.mapper.trade_refund_mapper import TradeRefundMapper
from module_trade.definitions.constants.error_code_constants import ErrorCodeConstants as Errors
from module_trade.definitions.constants.trade_permission_constants import TradePermissions as Perm
from module_trade.service.bo.trade_state_bo import (
    Operator,
    Payment,
    TradeState,
    fulfillment_permission,
)
from module_trade.service.trade_query_service import TradeQueryService
from module_trade.util.trade_fact_utils import check_payment, check_refund


@service(interface=TradeQueryService)
class TradeQueryServiceImpl(TradeQueryService):
    pay_orders: PayOrderApi = Inject()
    pay_refunds: PayRefundApi = Inject()
    members: MemberUserApi = Inject()
    admins: AdminUserApi = Inject()
    config: ConfigApi = Inject()
    security: SecurityContext = Inject()
    auth: SecurityService = Inject()
    orders: TradeOrderMapper = Inject()
    refunds: TradeRefundMapper = Inject()
    logs: TradeOrderLogMapper = Inject()

    @override
    def account(self, domain: str) -> int:
        user = self.security.require()
        if user.realm != SecurityRealm.ACCOUNT or user.domain != domain:
            raise SecurityException(SecurityErrorCodes.INVALID)
        return int(user.account_id)

    @override
    async def admin(self, permissions: tuple[str, ...]) -> int:
        identifier = self.account("admin")
        if not await self.auth.has_permissions(*permissions):
            raise SecurityException(SecurityErrorCodes.DENIED)
        return identifier

    @staticmethod
    def _require[T](row: T | None) -> T:
        if row is None:
            raise ServiceException(Errors.NOT_FOUND)
        return row

    @override
    async def days(self, key: str) -> int:
        # ConfigApi 的值是字符串。只接收无符号、无前导零的十进制整数，不缓存或补初始值。
        value = await self.config.get_value("system", key)
        if not isinstance(value, str) or not re.fullmatch(r"[1-9]|[1-8][0-9]|90", value):
            raise ServiceException(GlobalErrorCodeConstants.ERROR_CONFIGURATION)
        return int(value)

    async def _auto_receive_at(self, state: TradeState) -> datetime | None:
        if state.order.state == "SHIPPED":
            return state.receive_deadline(await self.days("trade.auto_receive_days"))
        # 不追改历史订单已经记录的期限，未发货订单该列为空。
        return state.order.auto_receive_at

    async def _verify_version(self, identifier: int, version: int, member_id: int | None) -> None:
        # 订单及售后每次有效转换都推进订单版本。跨查询组装后，最后一次主库读必须仍命中原版本。
        if not await self.orders.has_version(identifier, version, member_id):
            raise ServiceException(Errors.VERSION_CONFLICT)

    async def _payment(self, order: TradeOrderDO) -> Payment:
        pay = await self.pay_orders.get_order("TRADE", order.pay_order_id, lock=False)
        check_payment(order, pay)
        return Payment.from_order(pay)

    async def _pay_refund(self, order: TradeOrderDO, row: TradeRefundDO) -> PayRefundRespDTO | None:
        if row.state in ("REQUESTED", "REJECTED"):
            return None
        pay = await self.pay_refunds.get_by_business("TRADE", row.biz_refund_no)
        if pay is not None:
            check_refund(order, row, pay)
        elif row.state == "SUCCESS":
            raise ServiceException(Errors.FACT_MISMATCH)
        return pay

    @override
    async def member_page(self, req: MemberOrderPageReqVO) -> MemberOrderPageRespVO:
        page = await self.orders.member_page(req, self.account("member"))
        states = await self._states(page.items)
        return MemberOrderPageRespVO(
            items=[view.order_summary(s) for s in states], total=page.total
        )

    async def _nicknames(self, ids: set[int]) -> dict[int, str | None]:
        # 会员可不设昵称，注销后公开接口不再返回该会员。
        if not ids:
            return {}
        users = await self.members.get_user_map(ids)
        return {key: user.nickname for key, user in users.items()}

    async def _staff_names(self, ids: set[int]) -> dict[int, str]:
        # 员工可被逻辑删除，且姓名受当前员工的数据范围约束。
        if not ids:
            return {}
        users = await self.admins.get_user_map(ids)
        return {key: user.nickname for key, user in users.items()}

    @override
    async def order_page(self, req: AdminOrderPageReqVO) -> AdminOrderPageRespVO:
        await self.admin(Perm.ORDER_READ)
        page = await self.orders.admin_page(req)
        states = await self._states(page.items)
        members = await self._nicknames({row.member_id for row in page.items})
        staff = await self._staff_names(
            {row.claimed_by for row in page.items if row.claimed_by is not None}
        )
        return AdminOrderPageRespVO(
            items=[view.admin_summary(s, members, staff) for s in states], total=page.total
        )

    async def _states(self, items: list[TradeOrderDO]) -> list[TradeState]:
        if not items:
            return []
        latest = await self.refunds.latest_states([row.id for row in items])
        # 订单允许从未发起售后。
        return [TradeState(row, await self._payment(row), latest.get(row.id)) for row in items]

    @override
    async def member_order(self, identifier: int) -> MemberOrderDetailRespVO:
        member_id = self.account("member")
        order = self._require(await self.orders.by_member(identifier, member_id))
        version = order.version
        payment = await self._payment(order)
        history = await self.refunds.history(order.id)
        state = TradeState(order, payment, history[0].state if history else None)
        refunds = [view.member_refund(row, await self._pay_refund(order, row)) for row in history]
        auto_receive_at = await self._auto_receive_at(state)
        # 只有已完成且满足其余申请条件时才需要计算售后截止时间。
        can_apply = state.accepts_application
        days = (
            await self.days("trade.self_refund_days")
            if can_apply and order.state == "COMPLETED"
            else None
        )
        await self._verify_version(identifier, version, member_id)
        now = datetime.now(UTC).replace(tzinfo=None, microsecond=0)
        if days is not None:
            can_apply = state.in_window(now, days)
        return view.member_detail(
            state,
            refunds,
            now,
            auto_receive_at=auto_receive_at,
            can_apply_refund=can_apply,
        )

    @override
    async def order(self, identifier: int) -> AdminOrderDetailRespVO:
        account = await self.admin(Perm.ORDER_READ)
        row = self._require(await self.orders.by_id(identifier))
        version = row.version
        (state,) = await self._states([row])
        grants = set(Perm.ORDER_READ)
        if row.state == "WAIT_PAY" and await self.auth.has_permissions(*Perm.CANCEL):
            grants.update(Perm.CANCEL)
        if row.state in ("TO_FULFILL", "FULFILLING"):
            for permission in (
                fulfillment_permission(row),
                Perm.ORDER_CLAIM,
                Perm.ORDER_RELEASE,
                Perm.ORDER_HANDOVER,
            ):
                if await self.auth.has_permissions(permission):
                    grants.add(permission)
        operator = Operator("ADMIN", account, frozenset(grants), None)
        timeline = await self.logs.timeline(row.id)
        member_ids = {row.member_id}
        staff_ids = set() if row.claimed_by is None else {row.claimed_by}
        for log in timeline:
            if log.actor_type == "MEMBER":
                member_ids.add(log.actor_id)
            elif log.actor_type == "ADMIN":
                staff_ids.add(log.actor_id)
        members = await self._nicknames(member_ids)
        staff = await self._staff_names(staff_ids)
        auto_receive_at = await self._auto_receive_at(state)
        await self._verify_version(identifier, version, member_id=None)
        return view.admin_detail(
            state, operator, timeline, members, staff, auto_receive_at=auto_receive_at
        )

    @override
    async def refund_page(self, req: RefundPageReqVO) -> RefundPageRespVO:
        await self.admin(Perm.REFUND_READ)
        page = await self.refunds.page(req)
        if not page.items:
            return RefundPageRespVO(items=[], total=page.total)
        orders = await self.orders.by_ids({row.order_id for row in page.items})
        members = await self._nicknames({order.member_id for order in orders.values()})
        items = []
        for row in page.items:
            order = orders[row.order_id]
            state = TradeState(order, await self._payment(order), row.state)
            items.append(
                view.refund_summary(
                    state, row, await self._pay_refund(order, row), members.get(order.member_id)
                )
            )
        return RefundPageRespVO(items=items, total=page.total)

    @override
    async def refund(self, identifier: int) -> RefundDetailRespVO:
        await self.admin(Perm.REFUND_READ)
        row, order = self._require(await self.refunds.with_order(identifier))
        version = order.version
        state = TradeState(order, await self._payment(order), row.state)
        payment = await self._pay_refund(order, row)
        grants = set(Perm.REFUND_READ)
        for permissions in (Perm.REVIEW, Perm.PAYOUT, Perm.RETRY):
            if not await self.auth.has_permissions(*permissions):
                break
            grants.update(permissions)
        members = await self._nicknames({order.member_id})
        await self._verify_version(order.id, version, member_id=None)
        return view.refund_detail(
            state, row, payment, frozenset(grants), members.get(order.member_id)
        )
