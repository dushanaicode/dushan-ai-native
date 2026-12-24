from typing import Self

from pydantic import Field, model_validator
from pydantic_core import PydanticCustomError

from framework.common.schemas.request import IdReqVO


class ModelUpdateReqVO(IdReqVO):
    version: int = Field(strict=True, ge=1, le=2147483647)
    name: str = Field(min_length=1, max_length=64)
    context_tokens: int = Field(strict=True, ge=4096, le=2097152)
    output_tokens: int = Field(strict=True, ge=64, le=8192)

    @model_validator(mode="after")
    def check_output_tokens(self) -> Self:
        if self.output_tokens >= self.context_tokens:
            raise PydanticCustomError("validation.ai.output_tokens", "输出上限必须小于上下文长度")
        return self
