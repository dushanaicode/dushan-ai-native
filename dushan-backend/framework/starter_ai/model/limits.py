from typing import Literal, Self

from pydantic import Field, model_validator

from framework.starter_ai.model.contract_dto import ContractDTO

type Mode = Literal["read_only", "read_write"]


class Limits(ContractDTO):
    """模块解析 ai.* 字符串后构造。禁止用种子代替缺项。"""

    enabled: bool
    mode: Mode
    max_steps: int = Field(ge=1, le=12)
    max_tool_calls: int = Field(ge=1, le=12)
    max_input_bytes: int = Field(ge=4096, le=262144)
    max_output_tokens: int = Field(ge=64, le=8192)
    max_total_tokens: int = Field(ge=4096, le=524288)
    tool_limit: int = Field(ge=1, le=8)
    result_bytes: int = Field(ge=512, le=32768)
    turn_seconds: int = Field(ge=10, le=300)
    tool_seconds: int = Field(ge=1, le=30)
    confirm_seconds: int = Field(ge=30, le=900)

    @model_validator(mode="after")
    def check_bounds(self) -> Self:
        if self.tool_seconds >= self.turn_seconds:
            raise ValueError("tool_seconds 必须小于 turn_seconds")
        if self.result_bytes >= self.max_input_bytes:
            raise ValueError("result_bytes 必须小于 max_input_bytes")
        if self.max_output_tokens >= self.max_total_tokens:
            raise ValueError("max_output_tokens 必须小于 max_total_tokens")
        return self
