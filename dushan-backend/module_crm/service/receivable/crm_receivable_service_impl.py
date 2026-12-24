from datetime import UTC, datetime
from typing import Literal, override

from sqlalchemy import select

from framework.common.dates import DateUtils
from framework.common.enums import StatusEnum
from framework.common.exception import ServiceException
from framework.common.page import PageResult
from framework.starter_database.public import (
    DatabaseErrorCodes,
    DatabaseException,
    SessionProvider,
    transactional,
)
from framework.starter_di.public import Inject, service
from framework.starter_security.public import (
    SecurityContext,
    SecurityErrorCodes,
    SecurityException,
    SecurityRealm,
)
from module_crm.controller.admin.receivable.vo.crm_receivable_create_req_vo import (
    CrmReceivableCreateReqVO,
)
from module_crm.controller.admin.receivable.vo.crm_receivable_page_req_vo import (
    CrmReceivablePageReqVO,
)
from module_crm.controller.admin.receivable.vo.crm_receivable_resp_vo import CrmReceivableRespVO
from module_crm.dal.dataobject.customer.crm_customer_do import CrmCustomerDO
from module_crm.dal.dataobject.receivable.crm_receivable_do import CrmReceivableDO
from module_crm.dal.mapper.customer.crm_customer_mapper import CrmCustomerMapper
from module_crm.dal.mapper.receivable.crm_receivable_mapper import CrmReceivableMapper
from module_crm.definitions.constants.error_code_constants import ErrorCodeConstants
from module_crm.service.bpm.contracts import (
    BpmApprovalService,
    CrmSettlementService,
    Direct,
    ReceivableSnapshot,
    Submission,
    Submitted,
)
from module_crm.service.receivable.crm_receivable_service import CrmReceivableService
from module_system.api.permission.permission_api import PermissionApi
from module_system.api.user.admin_user_api import AdminUserApi


@service(interface=CrmReceivableService)
class CrmReceivableServiceImpl(CrmReceivableService):
    customers: CrmCustomerMapper = Inject()
    receivables: CrmReceivableMapper = Inject()
    date_utils: DateUtils = Inject()
    database: SessionProvider = Inject()
    security: SecurityContext = Inject()
    permissions: PermissionApi = Inject()
    users: AdminUserApi = Inject()
    approvals: BpmApprovalService = Inject()
    settlement: CrmSettlementService = Inject()

    @transactional
    async def _authorize(self, *actions: str) -> int:
        session = self.security.require()
        if session.realm is not SecurityRealm.ACCOUNT or session.domain != "admin":
            raise SecurityException(SecurityErrorCodes.INVALID)
        user_id = int(session.account_id)
        revision = await self.permissions.current_revision()
        user = await self.users.get_user(user_id)
        if user is None or user.status != StatusEnum.ENABLE.code:
            raise SecurityException(SecurityErrorCodes.DENIED)
        required = {"crm:customer:query", "crm:receivable:query", *actions}
        if not required.issubset(await self.permissions.get_user_permission_codes(user_id)):
            raise SecurityException(SecurityErrorCodes.DENIED)
        return revision

    async def _verify_revision(self, revision: int) -> None:
        if await self.permissions.lock_current_revision() != revision:
            raise ServiceException(ErrorCodeConstants.AUTH_CHANGED)

    @override
    @transactional
    async def page_receivables(
        self, query: CrmReceivablePageReqVO
    ) -> PageResult[CrmReceivableRespVO]:
        await self._authorize()
        today = self.date_utils.now().date()
        customers = select(CrmCustomerDO.id).where(
            CrmCustomerDO.deleted.is_(False), CrmCustomerDO.stage == "CUSTOMER"
        )
        page = await self.receivables.select_page(query, customers)
        names = {
            row.id: row.name
            for row in await self.customers.select_by_ids({item.customer_id for item in page.items})
        }
        enabled, version, active = await self.approvals.page_context(
            {item.id for item in page.items}
        )
        return page.map(
            lambda item: CrmReceivableRespVO(
                id=item.id,
                customer_id=item.customer_id,
                customer_name=names[item.customer_id],
                entry_no=item.entry_no,
                title=item.title,
                amount_fen=item.amount_fen,
                due_date=item.due_date,
                state=item.state,
                closed_at=item.closed_at,
                overdue=item.state == "OPEN" and item.due_date < today,
                approval_enabled=enabled,
                approval_rule_version=version,
                approving=item.id in active,
                approval_instance_id=active[item.id][0] if item.id in active else None,
                can_view_approval=item.id in active and active[item.id][1],
            )
        )

    @staticmethod
    def _replay(item: CrmReceivableDO, req: CrmReceivableCreateReqVO) -> int:
        if (item.entry_no, item.customer_id, item.title, item.amount_fen, item.due_date) != (
            req.entry_no,
            req.customer_id,
            req.title,
            req.amount_fen,
            req.due_date,
        ):
            raise ServiceException(ErrorCodeConstants.ENTRY_CONFLICT)
        return item.id

    @override
    async def create_receivable(self, req: CrmReceivableCreateReqVO) -> int:
        try:
            return await self._register(req)
        except DatabaseException as error:
            if error.error_code is not DatabaseErrorCodes.UNIQUE_VIOLATION:
                raise
            # 不同客户可并发使用同一单号，冲突事务回滚后从主库核对原单。
            existing = await self.receivables.select_by_entry(req.entry_no)
            if existing is None:
                raise
            return self._replay(existing, req)

    @transactional
    async def _register(self, req: CrmReceivableCreateReqVO) -> int:
        customer = await self.customers.lock(req.customer_id)
        if customer is None:
            raise ServiceException(ErrorCodeConstants.CUSTOMER_NOT_EXISTS)
        if customer.stage != "CUSTOMER":
            raise ServiceException(ErrorCodeConstants.CUSTOMER_REQUIRED)
        existing = await self.receivables.select_by_entry(req.entry_no)
        if existing is not None:
            return self._replay(existing, req)
        item = CrmReceivableDO(
            **req.to_write_dict(
                fields={"customer_id", "entry_no", "title", "amount_fen", "due_date"},
                exclude_unset=False,
            ),
            state="OPEN",
            closed_at=None,
        )
        await self.receivables.insert(item)
        return item.id

    @override
    async def settle_receivable(
        self, item_id: int, submission: Submission | None
    ) -> Direct | Submitted:
        revision = await self._authorize("crm:receivable:settle")
        # 授权预读在事务外，避免行锁等待前的读视图影响锁内判断。
        async with self.database.transaction():
            snapshot = await self.settlement.lock_for_approval(item_id)
            result = await self.approvals.submit_or_direct(snapshot, submission)
            await self._verify_revision(revision)
            if isinstance(result, Direct):
                await self._close_locked(snapshot, "RECEIVED")
            return result

    @override
    async def void_receivable(self, item_id: int) -> None:
        revision = await self._authorize("crm:receivable:void")
        async with self.database.transaction():
            snapshot = await self.settlement.lock_for_approval(item_id)
            await self.approvals.require_no_pending(item_id)
            await self._verify_revision(revision)
            await self._close_locked(snapshot, "VOID")

    async def _close_locked(
        self, item: ReceivableSnapshot, state: Literal["RECEIVED", "VOID"]
    ) -> None:
        if item.state == state:
            return
        if item.state != "OPEN" or item.closed_at is not None:
            raise ServiceException(ErrorCodeConstants.STATE_CONFLICT)
        if (
            await self.receivables.close_open(
                item.id, state, datetime.now(UTC).replace(tzinfo=None)
            )
            != 1
        ):
            raise ServiceException(ErrorCodeConstants.STATE_CONFLICT)
