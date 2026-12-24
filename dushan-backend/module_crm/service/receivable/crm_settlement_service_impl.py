from dataclasses import replace
from datetime import UTC, datetime
from typing import override

from framework.common.exception import ServiceException
from framework.starter_di.public import Inject, service
from module_crm.dal.mapper.customer.crm_customer_mapper import CrmCustomerMapper
from module_crm.dal.mapper.receivable.crm_receivable_mapper import CrmReceivableMapper
from module_crm.definitions.constants.error_code_constants import ErrorCodeConstants
from module_crm.service.bpm.contracts import CrmSettlementService, ReceivableSnapshot


@service(interface=CrmSettlementService)
class CrmSettlementServiceImpl(CrmSettlementService):
    """只加入调用方的事务。实例占用和末步决定由审批服务持锁核验。"""

    receivables: CrmReceivableMapper = Inject()
    customers: CrmCustomerMapper = Inject()

    @override
    async def lock_for_approval(self, receivable_id: int) -> ReceivableSnapshot:
        item = await self.receivables.lock(receivable_id)
        if item is None:
            raise ServiceException(ErrorCodeConstants.RECEIVABLE_NOT_EXISTS)
        # 当前读，避免在等待规则锁之前建立一致性读快照。
        customer = await self.customers.lock(item.customer_id)
        if customer is None or customer.stage != "CUSTOMER":
            raise ServiceException(ErrorCodeConstants.RECEIVABLE_NOT_EXISTS)
        return ReceivableSnapshot(
            id=item.id,
            customer_id=item.customer_id,
            customer_name=customer.name,
            entry_no=item.entry_no,
            title=item.title,
            amount_fen=item.amount_fen,
            due_date=item.due_date,
            state=item.state,
            closed_at=item.closed_at,
        )

    @override
    async def apply_approved(
        self, instance_id: int, expected_snapshot: ReceivableSnapshot
    ) -> datetime:
        if (
            instance_id <= 0
            or expected_snapshot.state != "OPEN"
            or expected_snapshot.closed_at is not None
        ):
            raise ServiceException(ErrorCodeConstants.RECEIVABLE_CHANGED)
        current = await self.lock_for_approval(expected_snapshot.id)
        # 客户改名不改变债权，其余冻结字段、状态和关闭时间必须全部匹配。
        if replace(current, customer_name=expected_snapshot.customer_name) != expected_snapshot:
            raise ServiceException(ErrorCodeConstants.RECEIVABLE_CHANGED)
        closed_at = datetime.now(UTC).replace(tzinfo=None)
        if await self.receivables.close_open(current.id, "RECEIVED", closed_at) != 1:
            raise ServiceException(ErrorCodeConstants.RECEIVABLE_CHANGED)
        return closed_at
