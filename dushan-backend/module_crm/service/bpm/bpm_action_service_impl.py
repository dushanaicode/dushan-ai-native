from dataclasses import replace
from datetime import UTC, datetime

from framework.common.exception import ServiceException
from framework.starter_database.public import transactional
from framework.starter_di.public import Inject, service
from module_crm.controller.admin.bpm.vo.bpm_vo import (
    ActionRespVO,
    ApproveReqVO,
    InstanceReqVO,
    InstanceStatus,
    RejectReqVO,
    TerminateReqVO,
)
from module_crm.dal.dataobject.bpm.bpm_cc_do import BpmCcDO
from module_crm.dal.dataobject.bpm.bpm_instance_do import BpmInstanceDO
from module_crm.dal.dataobject.bpm.bpm_task_do import BpmTaskDO
from module_crm.dal.mapper.bpm.bpm_cc_mapper import BpmCcMapper
from module_crm.dal.mapper.bpm.bpm_instance_mapper import BpmInstanceMapper
from module_crm.dal.mapper.bpm.bpm_task_mapper import BpmTaskMapper
from module_crm.definitions.constants.error_code_constants import ErrorCodeConstants as Errors
from module_crm.service.bpm.bpm_access_service import (
    HANDLE,
    SETTLE,
    TERMINATE,
    WITHDRAW,
    BpmAccessService,
)
from module_crm.service.bpm.bpm_action_service import BpmActionService
from module_crm.service.bpm.bpm_notice_service import BpmNoticeService
from module_crm.service.bpm.contracts import BIZ_TYPE, CrmSettlementService, ReceivableSnapshot


@service(interface=BpmActionService)
class BpmActionServiceImpl(BpmActionService):
    access: BpmAccessService = Inject()
    settlement: CrmSettlementService = Inject()
    instances: BpmInstanceMapper = Inject()
    tasks: BpmTaskMapper = Inject()
    copies: BpmCcMapper = Inject()
    notices: BpmNoticeService = Inject()

    async def handle(self, req: ApproveReqVO | RejectReqVO) -> ActionRespVO:
        revision = await self.access.revision()
        uid, _ = await self.access.require(HANDLE)
        location = await self.tasks.locate(BIZ_TYPE, uid, req.task_id)
        if location is None:
            raise ServiceException(Errors.NOT_VISIBLE)
        return await self._act(*location, req, uid, revision)

    async def withdraw(self, req: InstanceReqVO) -> ActionRespVO:
        revision = await self.access.revision()
        uid, _ = await self.access.require(WITHDRAW)
        rid = await self.instances.locate(BIZ_TYPE, req.instance_id, uid)
        if rid is None:
            raise ServiceException(Errors.NOT_VISIBLE)
        return await self._act(rid, req.instance_id, req, uid, revision)

    async def _admin(self) -> int:
        uid, codes = await self.access.require(TERMINATE)
        if not await self.access.full_admin(uid, codes):
            raise ServiceException(Errors.TERMINATE_DENIED)
        return uid

    async def terminate(self, req: TerminateReqVO) -> ActionRespVO:
        revision = await self.access.revision()
        uid = await self._admin()
        rid = await self.instances.locate(BIZ_TYPE, req.instance_id, None)
        if rid is None:
            raise ServiceException(Errors.TERMINATE_DENIED)
        return await self._act(rid, req.instance_id, req, uid, revision)

    async def _blocked(self, row: BpmInstanceDO, group: list[BpmTaskDO]) -> bool:
        # 仅在两次确认全范围后，缺失的员工记录才可作为失效证据。
        starter = [row.starter_id]
        if row.current_step == 1 and await self.access.eligible(starter, WITHDRAW):
            return False
        if not await self.access.eligible(starter, SETTLE):
            return True
        if not await self.access.eligible([t.assignee_id for t in group], HANDLE):
            return True
        if row.current_step == 1 and row.second_user_ids:
            second = {int(x) for x in row.second_user_ids}
            return await self.access.eligible(second, HANDLE) != second
        return False

    @staticmethod
    def _expected(row: BpmInstanceDO) -> ReceivableSnapshot:
        return ReceivableSnapshot(
            id=row.receivable_id,
            customer_id=row.customer_id,
            customer_name=row.customer_name,
            entry_no=row.entry_no,
            title=row.title,
            amount_fen=row.amount_fen,
            due_date=row.due_date,
            state="OPEN",
            closed_at=None,
        )

    @transactional
    async def _act(
        self,
        rid: int,
        iid: int,
        req: ApproveReqVO | RejectReqVO | InstanceReqVO,
        actor: int,
        revision: int,
    ) -> ActionRespVO:
        # 定位读已结束。写事务严格按应收、在途实例、当前组任务顺序取锁。
        snapshot = await self.settlement.lock_for_approval(rid)
        row = await self.instances.lock_active(BIZ_TYPE, rid)
        denied = Errors.TASK_CLOSED
        if isinstance(req, TerminateReqVO):
            denied = Errors.TERMINATE_DENIED
        elif isinstance(req, InstanceReqVO):
            denied = Errors.WITHDRAW_DENIED
        if (
            row is None
            or row.id != iid
            or row.status != "RUNNING"
            or row.current_step not in (1, 2)
        ):
            raise ServiceException(denied)
        step = row.current_step
        group = await self.tasks.lock_group(iid, step)
        if not group or any(t.status != "PENDING" for t in group):
            raise ServiceException(denied)
        # 先识别等锁期间的变更。末步回调和抄送写完后再锁授权版本，避免先锁授权再取业务锁。
        if await self.access.revision() != revision or self.access.account() != actor:
            raise ServiceException(Errors.AUTH_CHANGED)
        if snapshot.id != rid or snapshot.customer_id != row.customer_id:
            raise ServiceException(Errors.RECEIVABLE_CHANGED)
        now = datetime.now(UTC).replace(tzinfo=None)
        status: InstanceStatus
        reason = None
        cancel = [t.id for t in group]
        if isinstance(req, TerminateReqVO):
            await self._admin()
            if not await self._blocked(row, group):
                raise ServiceException(denied)
            status = "TERMINATED"
            reason = req.reason
        elif isinstance(req, InstanceReqVO):
            await self.access.require(WITHDRAW)
            if actor != row.starter_id or step != 1:
                raise ServiceException(denied)
            status = "WITHDRAWN"
        else:
            await self.access.require(HANDLE)
            mine = next((t for t in group if t.id == req.task_id and t.assignee_id == actor), None)
            if mine is None or row.starter_id == actor:
                raise ServiceException(denied)
            status = "REJECTED" if isinstance(req, RejectReqVO) else "APPROVED"
            if await self.tasks.decide(mine, status, req.opinion, now) != 1:
                raise ServiceException(denied)
            cancel.remove(mine.id)
        if await self.tasks.cancel(iid, step, cancel, now) != len(cancel):
            raise ServiceException(denied)

        copies: list[int] = []
        if status == "APPROVED" and step == 1 and row.second_user_ids:
            second = [int(uid) for uid in row.second_user_ids]
            await self.access.validate(second, HANDLE)
            await self.tasks.insert_batch(
                [
                    BpmTaskDO(instance_id=iid, step_no=2, assignee_id=uid, status="PENDING")
                    for uid in second
                ]
            )
            status = "RUNNING"
            self.notices.pending(second)
        elif status == "APPROVED":
            await self.access.validate([row.starter_id], SETTLE)
            expected = self._expected(row)
            if replace(snapshot, customer_name=row.customer_name) != expected:
                raise ServiceException(Errors.RECEIVABLE_CHANGED)
            now = await self.settlement.apply_approved(iid, expected)
            copies = [int(uid) for uid in row.cc_user_ids]
        if await self.instances.transition(row, status, actor, now, reason) != 1:
            raise ServiceException(denied)
        if copies:
            await self.copies.insert_batch(
                [BpmCcDO(instance_id=iid, user_id=uid) for uid in copies]
            )
        if status != "RUNNING":
            self.notices.result(row.starter_id, status, copies)
        await self.access.verify(revision)
        return ActionRespVO(
            instance_id=str(iid), status=status, current_step=2 if status == "RUNNING" else None
        )
