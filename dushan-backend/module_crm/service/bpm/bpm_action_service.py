from typing import Protocol, runtime_checkable

from module_crm.controller.admin.bpm.vo.bpm_vo import (
    ActionRespVO,
    ApproveReqVO,
    InstanceReqVO,
    RejectReqVO,
    TerminateReqVO,
)


@runtime_checkable
class BpmActionService(Protocol):
    async def handle(self, req: ApproveReqVO | RejectReqVO) -> ActionRespVO: ...

    async def withdraw(self, req: InstanceReqVO) -> ActionRespVO: ...

    async def terminate(self, req: TerminateReqVO) -> ActionRespVO: ...
