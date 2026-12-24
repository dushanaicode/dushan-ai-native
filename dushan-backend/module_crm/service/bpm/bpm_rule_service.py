from typing import Protocol, runtime_checkable

from module_crm.controller.admin.bpm.vo.bpm_vo import RuleVO


@runtime_checkable
class BpmRuleService(Protocol):
    async def load(self, *, lock: bool) -> RuleVO: ...

    async def get(self) -> RuleVO: ...

    async def update(self, req: RuleVO) -> RuleVO: ...
