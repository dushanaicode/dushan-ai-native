from collections.abc import Mapping
from typing import Literal, Self

from pydantic import Field, model_validator

from framework.starter_ai.model.cancelled import Cancelled
from framework.starter_ai.model.contract_dto import ContractDTO, RequestId
from framework.starter_ai.model.delta import Delta
from framework.starter_ai.model.done import Done
from framework.starter_ai.model.error import Error
from framework.starter_ai.model.proposal import Proposal
from framework.starter_ai.model.search import Search
from framework.starter_ai.model.start import Start
from framework.starter_ai.model.tool_end import ToolEnd
from framework.starter_ai.model.tool_start import ToolStart
from framework.starter_ai.model.usage_event import UsageEvent

type EventName = Literal[
    "start",
    "search",
    "tool_start",
    "tool_end",
    "delta",
    "usage",
    "waiting",
    "done",
    "error",
    "cancelled",
]


type EventData = (
    Start | Search | ToolStart | ToolEnd | Delta | UsageEvent | Proposal | Done | Error | Cancelled
)


_EVENT_DATA: Mapping[EventName, type[ContractDTO]] = {
    "start": Start,
    "search": Search,
    "tool_start": ToolStart,
    "tool_end": ToolEnd,
    "delta": Delta,
    "usage": UsageEvent,
    "waiting": Proposal,
    "done": Done,
    "error": Error,
    "cancelled": Cancelled,
}


class AiEvent(ContractDTO):
    v: Literal[1]
    seq: int = Field(ge=1)
    request_id: RequestId
    type: EventName
    data: EventData

    @model_validator(mode="after")
    def check_payload(self) -> Self:
        if type(self.data) is not _EVENT_DATA[self.type]:
            raise ValueError("事件名与载荷类型不一致")
        return self
