from __future__ import annotations

from collections.abc import Collection
from datetime import datetime

from sqlalchemy import false, or_, select

from framework.common.page import PageResult
from framework.starter_database.public import BaseMapper
from framework.starter_di.public import mapper
from module_crm.controller.admin.bpm.vo.bpm_vo import MinePageReqVO
from module_crm.dal.dataobject.bpm.bpm_cc_do import BpmCcDO as Cc
from module_crm.dal.dataobject.bpm.bpm_instance_do import BpmInstanceDO as Instance
from module_crm.dal.dataobject.bpm.bpm_task_do import BpmTaskDO as Task


@mapper()
class BpmInstanceMapper(BaseMapper[Instance]):
    def __init__(self) -> None:
        super().__init__(Instance)

    async def lock_active(self, biz: str, receivable_id: int) -> Instance | None:
        stmt = (
            select(Instance)
            .where(
                Instance.biz_type == biz,
                Instance.receivable_id == receivable_id,
                Instance.active_slot == 0,
            )
            .with_for_update()
            .execution_options(populate_existing=True)
        )
        return (await self.execute(stmt)).scalar_one_or_none()

    async def lock_request(self, uid: int, request_id: str) -> Instance | None:
        stmt = (
            select(Instance)
            .where(Instance.starter_id == uid, Instance.request_id == request_id)
            .with_for_update()
            .execution_options(populate_existing=True)
        )
        return (await self.execute(stmt)).scalar_one_or_none()

    async def locate(self, biz: str, instance_id: int, starter_id: int | None) -> int | None:
        stmt = select(Instance.receivable_id).where(
            Instance.biz_type == biz, Instance.id == instance_id
        )
        if starter_id is not None:
            stmt = stmt.where(Instance.starter_id == starter_id)
        return (await self.read_from_primary(stmt)).scalar_one_or_none()

    async def transition(
        self, row: Instance, status: str, actor: int, now: datetime, reason: str | None
    ) -> int:
        changes: dict[str, object] = {"status": status}
        if status == "RUNNING":
            changes["current_step"] = 2
        else:
            changes.update(
                current_step=None,
                active_slot=row.id,
                finished_at=now,
                end_by=actor,
                end_reason=reason,
            )
        return await self.update_by_condition(
            changes,
            Instance.id == row.id,
            Instance.status == "RUNNING",
            Instance.active_slot == 0,
            Instance.current_step == row.current_step,
        )

    @staticmethod
    def _visible(uid: int, codes: set[str]):
        owning = select(Task.id).where(
            Task.instance_id == Instance.id, Task.assignee_id == uid, Task.deleted.is_(False)
        )
        terms = []
        if "bpm:instance:query" in codes:
            terms.append(Instance.starter_id == uid)
        if "bpm:task:todo" in codes:
            terms.append(
                owning.where(
                    Instance.status == "RUNNING",
                    Task.step_no == Instance.current_step,
                    Task.status == "PENDING",
                ).exists()
            )
        if "bpm:task:done" in codes:
            terms.append(owning.where(Task.status.in_(("APPROVED", "REJECTED"))).exists())
        if "bpm:cc:query" in codes:
            terms.append(
                select(Cc.id)
                .where(
                    Instance.status == "APPROVED",
                    Cc.instance_id == Instance.id,
                    Cc.user_id == uid,
                    Cc.deleted.is_(False),
                )
                .exists()
            )
        return or_(false(), *terms)

    async def visible(
        self, biz: str, uid: int, codes: set[str], instance_id: int
    ) -> Instance | None:
        stmt = select(Instance).where(
            Instance.biz_type == biz, Instance.id == instance_id, self._visible(uid, codes)
        )
        return (await self.read_from_primary(stmt)).scalar_one_or_none()

    async def active_page(
        self, biz: str, uid: int, codes: set[str], receivables: Collection[int], admin: bool
    ) -> dict[int, tuple[int | None, bool]]:
        stmt = select(Instance.receivable_id, Instance.id, self._visible(uid, codes)).where(
            Instance.biz_type == biz,
            Instance.receivable_id.in_(receivables),
            Instance.active_slot == 0,
        )
        result = await self.read_from_primary(stmt)
        return {
            rid: (iid if visible or admin else None, bool(visible)) for rid, iid, visible in result
        }

    async def mine(self, biz: str, uid: int, req: MinePageReqVO) -> PageResult[Instance]:
        stmt = select(Instance).where(Instance.biz_type == biz, Instance.starter_id == uid)
        if req.entry_no is not None:
            stmt = stmt.where(Instance.entry_no == req.entry_no)
        if req.status is not None:
            stmt = stmt.where(Instance.status == req.status)
        if req.request_id is not None:
            stmt = stmt.where(Instance.request_id == req.request_id)
        return await self.paginate_query(
            stmt.order_by(Instance.create_time.desc(), Instance.id.desc()), req
        )
