from typing import Literal

from pydantic import Field, field_validator, model_validator
from pydantic_core import PydanticCustomError

from framework.common.schemas import BaseRequestVO


class CacheCleanupReqVO(BaseRequestVO):
    preset: Literal["business", "authentication", "mq", "jobs"]
    db_name: str = Field(min_length=1, max_length=63)
    confirmation: Literal["CLEAR"] | None = None

    @field_validator("db_name")
    @classmethod
    def validate_db_name(cls, value: str) -> str:
        if not value.strip():
            raise PydanticCustomError(
                "validation.infra.cache.connection", "目标 Redis 连接不能为空"
            )
        return value

    @model_validator(mode="after")
    def require_confirmation(self):
        if self.preset != "business" and self.confirmation != "CLEAR":
            raise PydanticCustomError(
                "validation.infra.cache.confirm", "高风险清理必须明确输入 CLEAR 确认"
            )
        return self
