from pydantic import Field

from module_ai.controller.admin.chat.vo.turn_key_req_vo import TurnKeyReqVO


class ChatSendReqVO(TurnKeyReqVO):
    text: str = Field(min_length=1, max_length=4000, pattern=r"\S", repr=False)
