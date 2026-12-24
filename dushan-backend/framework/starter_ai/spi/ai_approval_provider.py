from typing import Protocol, runtime_checkable

from framework.starter_ai.model.claim import Claim
from framework.starter_ai.model.decision import Decision
from framework.starter_ai.model.prepared_call import PreparedCall
from framework.starter_ai.model.proposal import Proposal
from framework.starter_ai.model.read_record import ReadRecord
from framework.starter_ai.model.receipt import Receipt
from framework.starter_ai.model.turn import Turn


@runtime_checkable
class AiApprovalProvider(Protocol):
    async def save(
        self, turn: Turn, call: PreparedCall, reads: tuple[ReadRecord, ...]
    ) -> Proposal: ...
    async def claim(self, decision: Decision) -> Claim | Receipt: ...
    async def dispatch_once(self, claim: Claim) -> Receipt: ...
