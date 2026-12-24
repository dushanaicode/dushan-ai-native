from collections.abc import Collection

from framework.common.exception import ServiceException
from framework.starter_database.public import SessionProvider, transactional
from framework.starter_di.public import Inject, service
from framework.starter_security.public import SecurityErrorCodes, SecurityException
from module_crm.dal.dataobject.bpm.bpm_instance_do import BpmInstanceDO
from module_crm.dal.dataobject.bpm.bpm_task_do import BpmTaskDO
from module_crm.dal.mapper.bpm.bpm_instance_mapper import BpmInstanceMapper
from module_crm.dal.mapper.bpm.bpm_task_mapper import BpmTaskMapper
from module_crm.definitions.constants.error_code_constants import ErrorCodeConstants as Errors
from module_crm.service.bpm.bpm_access_service import (
    COPY,
    HANDLE,
    LEDGER,
    MINE,
    SETTLE,
    BpmAccessService,
)
from module_crm.service.bpm.bpm_notice_service import BpmNoticeService
from module_crm.service.bpm.bpm_rule_service import BpmRuleService
from module_crm.service.bpm.contracts import (
    BIZ_TYPE,
    BpmApprovalService,
    Direct,
    PageContext,
    ReceivableSnapshot,
    Submission,
    Submitted,
)


@service(interface=BpmApprovalService)
class BpmApprovalServiceImpl(BpmApprovalService):
    database: SessionProvider = Inject()
    access: BpmAccessService = Inject()
    rules: BpmRuleService = Inject()
    instances: BpmInstanceMapper = Inject()
    tasks: BpmTaskMapper = Inject()
    notices: BpmNoticeService = Inject()

    @transactional
    async def page_context(self, receivable_ids: Collection[int]) -> PageContext:
        uid, codes = await self.access.require(LEDGER)
        rule = await self.rules.load(lock=False)
        if not receivable_ids:
            return rule.enabled, rule.version, {}
        admin = await self.access.full_admin(uid, codes)
        active = await self.instances.active_page(BIZ_TYPE, uid, codes, receivable_ids, admin)
        return rule.enabled, rule.version, active

    async def _free(self, receivable_id: int) -> None:
        if await self.instances.lock_active(BIZ_TYPE, receivable_id) is not None:
            raise ServiceException(Errors.ALREADY_RUNNING)

    async def require_no_pending(self, receivable_id: int) -> None:
        if not self.database.in_transaction():
            raise RuntimeError("作废必须持有应收款事务")
        await self.access.require((*LEDGER, "crm:receivable:void"))
        await self._free(receivable_id)

    async def submit_or_direct(
        self, snapshot: ReceivableSnapshot, submission: Submission | None
    ) -> Direct | Submitted:
        if not self.database.in_transaction():
            raise RuntimeError("标收必须持有应收款事务")
        uid = self.access.account()
        # CRM 已锁定应收。所有送审先锁同一规则，再当前读请求键，跨应收的同键也按序判断。
        rule = await self.rules.load(lock=True)
        revision = await self.access.revision()
        _, codes = await self.access.require(SETTLE)
        if submission is not None:
            version, key = submission
            old = await self.instances.lock_request(uid, key)
            if old is not None:
                if (old.biz_type, old.receivable_id, old.rule_version) != (
                    BIZ_TYPE,
                    snapshot.id,
                    version,
                ):
                    raise ServiceException(Errors.REQUEST_CONFLICT)
                raise ServiceException(
                    Errors.ALREADY_RUNNING if old.status == "RUNNING" else Errors.REQUEST_USED
                )
        await self._free(snapshot.id)
        if not rule.enabled and submission is None:
            await self.access.verify(revision)
            return Direct()
        if not rule.enabled or submission is None or submission[0] != rule.version:
            raise ServiceException(Errors.RULE_CHANGED)
        if not set(MINE) <= codes:
            raise SecurityException(SecurityErrorCodes.DENIED)
        if snapshot.state != "OPEN" or snapshot.closed_at is not None:
            raise ServiceException(Errors.STATE_CONFLICT)
        second = (
            rule.second_user_ids
            if rule.threshold_fen is not None and snapshot.amount_fen > rule.threshold_fen
            else []
        )
        people = rule.first_user_ids + second
        if uid in people:
            raise ServiceException(Errors.SELF_APPROVAL)
        await self.access.validate(people, HANDLE)
        await self.access.validate(rule.cc_user_ids, COPY)
        instance = BpmInstanceDO(
            biz_type=BIZ_TYPE,
            receivable_id=snapshot.id,
            starter_id=uid,
            request_id=submission[1],
            rule_version=rule.version,
            threshold_fen=rule.threshold_fen,
            second_user_ids=[str(x) for x in second],
            cc_user_ids=[str(x) for x in rule.cc_user_ids],
            customer_id=snapshot.customer_id,
            customer_name=snapshot.customer_name,
            entry_no=snapshot.entry_no,
            title=snapshot.title,
            amount_fen=snapshot.amount_fen,
            due_date=snapshot.due_date,
            status="RUNNING",
            current_step=1,
            active_slot=0,
        )
        await self.instances.insert(instance)
        await self.tasks.insert_batch(
            [
                BpmTaskDO(instance_id=instance.id, step_no=1, assignee_id=user, status="PENDING")
                for user in rule.first_user_ids
            ]
        )
        await self.access.verify(revision)
        self.notices.pending(rule.first_user_ids)
        return Submitted(instance.id)
