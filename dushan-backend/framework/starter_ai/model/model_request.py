from typing import Annotated, Literal, Self

from pydantic import Field, PrivateAttr

from framework.starter_ai.model.contract_dto import ContractDTO
from framework.starter_ai.model.finish_chunk import FinishChunk
from framework.starter_ai.model.model_message import ModelMessage
from framework.starter_ai.model.model_tool import ModelTool
from framework.starter_ai.model.text_chunk import TextChunk
from framework.starter_ai.model.tool_delta_chunk import ToolDeltaChunk
from framework.starter_ai.model.usage_chunk import UsageChunk


class ModelRequest(ContractDTO):
    messages: tuple[ModelMessage, ...] = Field(repr=False)
    tools: tuple[ModelTool, ...]
    max_tokens: int = Field(gt=0)

    # 仅在构造协议请求时使用，不改变公开 DTO 的字段和序列化。
    _tool_choice: Literal["none"] | None = PrivateAttr(default=None)

    @property
    def tool_choice(self) -> Literal["none"] | None:
        return self._tool_choice

    def for_summary(self) -> Self:
        request = self.model_copy()
        request._tool_choice = "none"
        return request


type ModelChunk = Annotated[
    TextChunk | ToolDeltaChunk | UsageChunk | FinishChunk, Field(discriminator="kind")
]
