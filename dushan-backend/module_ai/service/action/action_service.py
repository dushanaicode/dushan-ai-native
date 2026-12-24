from typing import Protocol, runtime_checkable

from framework.starter_ai.public import (
    Claim,
    Decision,
    PreparedCall,
    Proposal,
    ReadRecord,
    Receipt,
    Turn,
)
from module_ai.controller.admin.chat.vo.turn_key_req_vo import TurnKeyReqVO
from module_ai.controller.admin.chat.vo.turn_resp_vo import TurnRespVO


@runtime_checkable
class ActionService(Protocol):
    async def save(
        self, turn: Turn, call: PreparedCall, reads: tuple[ReadRecord, ...]
    ) -> Proposal: ...
    async def claim(self, decision: Decision) -> Claim | Receipt: ...
    async def dispatch_once(self, claim: Claim) -> Receipt: ...
    async def read(self, identifier: int) -> Receipt: ...
    async def turn(self, req: TurnKeyReqVO) -> TurnRespVO: ...
