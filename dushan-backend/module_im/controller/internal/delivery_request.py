from typing import Literal

from pydantic import Field

from framework.common.contracts import SnowflakeIdInput
from module_im.controller.internal.reference_request import ReferenceRequest


class DeliveryRequest(ReferenceRequest):
    op: Literal["delivery"]
    conversation_id: SnowflakeIdInput = Field(alias="conversationId")
    seq: SnowflakeIdInput
