from typing import Protocol, runtime_checkable

from framework.common.page import PageResult
from module_crm.controller.admin.bpm.vo.bpm_vo import (
    ApprovalPageReqVO,
    CcRespVO,
    DetailRespVO,
    MinePageReqVO,
    MineRespVO,
    TaskRespVO,
)


@runtime_checkable
class BpmQueryService(Protocol):
    async def task_page(self, req: ApprovalPageReqVO) -> PageResult[TaskRespVO]: ...

    async def mine(self, req: MinePageReqVO) -> PageResult[MineRespVO]: ...

    async def cc(self, req: ApprovalPageReqVO) -> PageResult[CcRespVO]: ...

    async def detail(self, instance_id: int) -> DetailRespVO: ...
