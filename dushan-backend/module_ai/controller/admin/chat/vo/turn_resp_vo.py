from pydantic import Field

from framework.common.contracts import SnowflakeIdStr
from framework.common.schemas import BaseVO
from framework.starter_ai.public import RequestId
from module_ai.controller.admin.chat.vo.action_resp_vo import ActionRespVO
from module_ai.controller.admin.chat.vo.message_resp_vo import TurnState


class TurnRespVO(BaseVO):
    conversation_id: SnowflakeIdStr
    request_id: RequestId
    state: TurnState
    answer: str = Field(repr=False)
    error_code: int | None
    error_text: str | None
    action: ActionRespVO | None
