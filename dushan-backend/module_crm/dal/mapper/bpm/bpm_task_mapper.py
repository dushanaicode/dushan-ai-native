from __future__ import annotations

from datetime import datetime

from sqlalchemy import select

from framework.common.page import PageResult
from framework.starter_database.public import BaseMapper
from framework.starter_di.public import mapper
from module_crm.controller.admin.bpm.vo.bpm_vo import ApprovalPageReqVO, DonePageReqVO
from module_crm.dal.dataobject.bpm.bpm_instance_do import BpmInstanceDO as Instance
from module_crm.dal.dataobject.bpm.bpm_task_do import BpmTaskDO as Task


@mapper()
class BpmTaskMapper(BaseMapper[Task]):
    def __init__(self) -> None:
        super().__init__(Task)

    async def locate(self, biz: str, uid: int, task_id: int) -> tuple[int, int] | None:
        stmt = (
            select(Instance.receivable_id, Instance.id)
            .join(Task, Task.instance_id == Instance.id)
            .where(
                Instance.biz_type == biz,
                Instance.deleted.is_(False),
                Task.deleted.is_(False),
                Task.id == task_id,
                Task.assignee_id == uid,
            )
        )
        row = (await self.read_from_primary(stmt)).one_or_none()
        if row is None:
            return None
        return row[0], row[1]

    async def lock_group(self, instance_id: int, step: int) -> list[Task]:
        stmt = (
            select(Task)
            .where(Task.instance_id == instance_id, Task.step_no == step)
            .order_by(Task.id)
        )
        result = await self.execute(
            stmt.with_for_update().execution_options(populate_existing=True)
        )
        return list(result.scalars())

    async def decide(self, row: Task, decision: str, opinion: str | None, now: datetime) -> int:
        return await self.update_by_condition(
            {"status": decision, "opinion": opinion, "finished_at": now},
            Task.id == row.id,
            Task.assignee_id == row.assignee_id,
            Task.instance_id == row.instance_id,
            Task.step_no == row.step_no,
            Task.status == "PENDING",
        )

    async def cancel(self, instance_id: int, step: int, ids: list[int], now: datetime) -> int:
        if not ids:
            return 0
        return await self.update_by_condition(
            {"status": "CANCELLED", "finished_at": now},
            Task.instance_id == instance_id,
            Task.step_no == step,
            Task.id.in_(ids),
            Task.status == "PENDING",
        )

    async def history(self, instance_id: int) -> list[Task]:
        stmt = select(Task).where(Task.instance_id == instance_id).order_by(Task.step_no, Task.id)
        return list((await self.read_from_primary(stmt)).scalars())

    async def page(self, biz: str, uid: int, req: ApprovalPageReqVO) -> PageResult[Task]:
        stmt = (
            select(Task)
            .join(Instance, Task.instance_id == Instance.id)
            .where(Instance.biz_type == biz, Instance.deleted.is_(False), Task.assignee_id == uid)
        )
        if req.entry_no is not None:
            stmt = stmt.where(Instance.entry_no == req.entry_no)
        if isinstance(req, DonePageReqVO):
            stmt = stmt.where(Task.status.in_(("APPROVED", "REJECTED"))).order_by(
                Task.finished_at.desc(), Task.id.desc()
            )
            if req.task_status is not None:
                stmt = stmt.where(Task.status == req.task_status)
        else:
            stmt = stmt.where(
                Instance.status == "RUNNING",
                Task.step_no == Instance.current_step,
                Task.status == "PENDING",
            ).order_by(Task.create_time, Task.id)
        return await self.paginate_query(stmt, req)
