from datetime import UTC, datetime
from typing import Any

from framework.common.exception import ServiceException
from framework.common.page import PageResult
from framework.starter_database.public import transactional
from framework.starter_di.public import Inject, service
from module_crm.controller.admin.bpm.vo.bpm_vo import (
    ApprovalPageReqVO,
    AssigneeRespVO,
    CcRespVO,
    DetailRespVO,
    DonePageReqVO,
    MinePageReqVO,
    MineRespVO,
    StepRespVO,
    TaskRespVO,
)
from module_crm.dal.dataobject.bpm.bpm_cc_do import BpmCcDO
from module_crm.dal.dataobject.bpm.bpm_instance_do import BpmInstanceDO
from module_crm.dal.dataobject.bpm.bpm_task_do import BpmTaskDO
from module_crm.dal.mapper.bpm.bpm_cc_mapper import BpmCcMapper
from module_crm.dal.mapper.bpm.bpm_instance_mapper import BpmInstanceMapper
from module_crm.dal.mapper.bpm.bpm_task_mapper import BpmTaskMapper
from module_crm.definitions.constants.error_code_constants import ErrorCodeConstants as Errors
from module_crm.service.bpm.bpm_access_service import (
    COPY,
    DONE,
    HANDLE,
    LEDGER,
    MINE,
    TODO,
    WITHDRAW,
    BpmAccessService,
)
from module_crm.service.bpm.bpm_query_service import BpmQueryService
from module_crm.service.bpm.contracts import BIZ_TYPE


@service(interface=BpmQueryService)
class BpmQueryServiceImpl(BpmQueryService):
    access: BpmAccessService = Inject()
    instances: BpmInstanceMapper = Inject()
    tasks: BpmTaskMapper = Inject()
    copies: BpmCcMapper = Inject()

    @staticmethod
    def _time(value: datetime | None) -> datetime | None:
        return value.replace(tzinfo=UTC) if value is not None else None

    @classmethod
    def _summary(cls, row: BpmInstanceDO, names: dict[int, str]) -> dict[str, Any]:
        return dict(
            instance_id=str(row.id),
            biz_type=row.biz_type,
            receivable_id=str(row.receivable_id),
            entry_no=row.entry_no,
            customer_id=str(row.customer_id),
            customer_name=row.customer_name,
            title=row.title,
            amount_fen=row.amount_fen,
            due_date=row.due_date,
            starter_id=str(row.starter_id),
            starter_name=names.get(row.starter_id),
            started_at=cls._time(row.create_time),
            status=row.status,
            current_step=row.current_step,
            finished_at=cls._time(row.finished_at),
        )

    @staticmethod
    def _withdraw(row: BpmInstanceDO, uid: int, codes: set[str]) -> bool:
        return (
            row.starter_id == uid
            and row.status == "RUNNING"
            and row.current_step == 1
            and set(WITHDRAW) <= codes
        )

    @transactional
    async def task_page(self, req: ApprovalPageReqVO) -> PageResult[TaskRespVO]:
        uid, _ = await self.access.require(DONE if isinstance(req, DonePageReqVO) else TODO)
        page = await self.tasks.page(BIZ_TYPE, uid, req)
        rows = {
            r.id: r for r in await self.instances.select_by_ids({t.instance_id for t in page.items})
        }
        names = await self.access.enabled({row.starter_id for row in rows.values()})
        return page.map(
            lambda t: TaskRespVO(
                **self._summary(rows[t.instance_id], names),
                task_id=str(t.id),
                step_no=t.step_no,
                task_status=t.status,
                assigned_at=t.create_time.replace(tzinfo=UTC),
                handled_at=self._time(t.finished_at),
                opinion=t.opinion,
            )
        )

    @transactional
    async def mine(self, req: MinePageReqVO) -> PageResult[MineRespVO]:
        uid, codes = await self.access.require(MINE)
        page = await self.instances.mine(BIZ_TYPE, uid, req)
        names = await self.access.enabled([uid])
        return page.map(
            lambda row: MineRespVO(
                **self._summary(row, names),
                request_id=row.request_id,
                can_withdraw=self._withdraw(row, uid, codes),
            )
        )

    @transactional
    async def cc(self, req: ApprovalPageReqVO) -> PageResult[CcRespVO]:
        uid, _ = await self.access.require(COPY)
        page = await self.copies.mine(BIZ_TYPE, uid, req)
        rows = {
            r.id: r
            for r in await self.instances.select_by_ids({cc.instance_id for cc in page.items})
        }
        names = await self.access.enabled({row.starter_id for row in rows.values()})
        return page.map(
            lambda cc: CcRespVO(
                **self._summary(rows[cc.instance_id], names),
                cc_id=str(cc.id),
                copied_at=cc.create_time.replace(tzinfo=UTC),
            )
        )

    @classmethod
    def _assignee(cls, uid: int, names: dict[int, str], task: BpmTaskDO | None) -> AssigneeRespVO:
        return AssigneeRespVO(
            user_id=str(uid),
            display_name=names.get(uid),
            task_status=None if task is None else task.status,
            assigned_at=None if task is None else cls._time(task.create_time),
            finished_at=None if task is None else cls._time(task.finished_at),
            opinion=None if task is None else task.opinion,
        )

    @transactional
    async def detail(self, instance_id: int) -> DetailRespVO:
        uid, codes = await self.access.require(LEDGER)
        row = await self.instances.visible(BIZ_TYPE, uid, codes, instance_id)
        if row is None:
            raise ServiceException(Errors.NOT_VISIBLE)
        tasks = await self.tasks.history(instance_id)
        second = [int(x) for x in row.second_user_ids]
        names = await self.access.enabled(
            {row.starter_id, *second, *(t.assignee_id for t in tasks)}
        )
        steps = [
            StepRespVO(
                step_no=1,
                assignees=[
                    self._assignee(t.assignee_id, names, t) for t in tasks if t.step_no == 1
                ],
            )
        ]
        if second:
            assigned = {t.assignee_id: t for t in tasks if t.step_no == 2}
            steps.append(
                StepRespVO(
                    step_no=2,
                    assignees=[self._assignee(user, names, assigned.get(user)) for user in second],
                )
            )
        my_task = None
        if set(HANDLE) <= codes and row.status == "RUNNING":
            my_task = next(
                (
                    str(t.id)
                    for t in tasks
                    if t.assignee_id == uid
                    and t.step_no == row.current_step
                    and t.status == "PENDING"
                ),
                None,
            )
        can_handle = my_task is not None
        copied_at = None
        if set(COPY) <= codes and row.status == "APPROVED":
            copies = await self.copies.select_list(
                BpmCcDO.instance_id == instance_id, BpmCcDO.user_id == uid
            )
            if copies:
                copied_at = self._time(copies[0].create_time)
        return DetailRespVO(
            **self._summary(row, names),
            rule_version=row.rule_version,
            threshold_fen=row.threshold_fen,
            needs_second=bool(second),
            steps=steps,
            copied_at=copied_at,
            end_by=None if row.end_by is None else str(row.end_by),
            end_reason=row.end_reason,
            my_task_id=my_task,
            can_approve=can_handle,
            can_reject=can_handle,
            can_withdraw=self._withdraw(row, uid, codes),
        )
