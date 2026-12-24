from typing import Literal

from pydantic import Field

from framework.starter_ai.model.contract_dto import RequestId
from framework.starter_ai.model.decision import Choice
from framework.starter_ai.model.proposal import Proposal

type ActionState = Literal[
    "pending",
    "executing",
    "rejected",
    "expired",
    "succeeded",
    "not_executed",
    "rolled_back",
    "failed",
    "unknown",
]


type Outcome = Literal["not_executed", "rolled_back", "committed", "failed", "unknown"]


class Receipt(Proposal):
    state: ActionState
    outcome: Outcome | None
    decision: Choice | None
    error_code: int | None
    error_text: str | None
    error_message: str | None = Field(max_length=255, repr=False)
    note: str | None = Field(max_length=255)
    target_request_id: RequestId | None
