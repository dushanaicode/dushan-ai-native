from typing import Protocol, runtime_checkable

from framework.common.page import PageResult
from module_crm.controller.admin.receivable.vo.crm_receivable_create_req_vo import (
    CrmReceivableCreateReqVO,
)
from module_crm.controller.admin.receivable.vo.crm_receivable_page_req_vo import (
    CrmReceivablePageReqVO,
)
from module_crm.controller.admin.receivable.vo.crm_receivable_resp_vo import CrmReceivableRespVO
from module_crm.service.bpm.contracts import Direct, Submission, Submitted


@runtime_checkable
class CrmReceivableService(Protocol):
    async def page_receivables(
        self, query: CrmReceivablePageReqVO
    ) -> PageResult[CrmReceivableRespVO]: ...

    async def create_receivable(self, req: CrmReceivableCreateReqVO) -> int: ...

    async def settle_receivable(
        self, item_id: int, submission: Submission | None
    ) -> Direct | Submitted: ...

    async def void_receivable(self, item_id: int) -> None: ...
