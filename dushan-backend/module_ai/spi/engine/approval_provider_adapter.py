from typing import override

from framework.starter_ai.public import (
    AiApprovalProvider,
    Claim,
    Decision,
    PreparedCall,
    Proposal,
    ReadRecord,
    Receipt,
    Turn,
)
from framework.starter_di.public import Inject, service
from module_ai.service.action.action_service import ActionService


@service(interface=AiApprovalProvider)
class ApprovalProviderAdapter(AiApprovalProvider):
    actions: ActionService = Inject()

    @override
    async def save(self, turn: Turn, call: PreparedCall, reads: tuple[ReadRecord, ...]) -> Proposal:
        return await self.actions.save(turn, call, reads)

    @override
    async def claim(self, decision: Decision) -> Claim | Receipt:
        return await self.actions.claim(decision)

    @override
    async def dispatch_once(self, claim: Claim) -> Receipt:
        return await self.actions.dispatch_once(claim)
