from typing import Annotated

from pydantic import Field, field_validator
from pydantic_core import PydanticCustomError

from framework.common.schemas import BaseRequestVO


class KeyDetailReqVO(BaseRequestVO):
    """管理后台 - 缓存键详情查询 Request VO"""

    db_name: Annotated[
        str,
        Field(..., min_length=1, max_length=63, description="DB 配置名称"),
    ]
    key: Annotated[str, Field(..., min_length=1, description="Redis key")]

    @field_validator("db_name")
    @classmethod
    def validate_db_name(cls, value: str) -> str:
        if not value.strip():
            raise PydanticCustomError(
                "validation.infra.cache.connection", "目标 Redis 连接不能为空"
            )
        return value
