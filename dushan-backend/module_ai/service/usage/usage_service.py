from typing import Protocol, runtime_checkable

from framework.common.page import PageResult
from framework.starter_ai.public import Turn, Usage
from module_ai.controller.admin.usage.vo.usage_filter_req_vo import UsageFilterReqVO
from module_ai.controller.admin.usage.vo.usage_query_req_vo import UsageQueryReqVO
from module_ai.controller.admin.usage.vo.usage_record_vo import UsageRecordVO
from module_ai.controller.admin.usage.vo.usage_summary_resp_vo import UsageSummaryRespVO


@runtime_checkable
class UsageService(Protocol):
    async def started(self, turn: Turn, step: int) -> None: ...
    async def finished(self, turn: Turn, step: int, usage: Usage) -> None: ...
    async def page(self, req: UsageQueryReqVO) -> PageResult[UsageRecordVO]: ...
    async def model_names(self, ids: set[int]) -> dict[int, str]: ...
    async def summary(self, req: UsageFilterReqVO) -> UsageSummaryRespVO: ...
