from typing import Annotated

from pydantic import Field, field_validator
from pydantic_core import PydanticCustomError

from framework.common.schemas import BaseRequestVO


class ClearCacheByKeyReqVO(BaseRequestVO):
    """管理后台 - 按精确缓存键清除单条缓存 Request VO"""

    db_name: Annotated[
        str,
        Field(..., min_length=1, max_length=63, description="目标 Redis DB 配置名称"),
    ]
    cache_key: Annotated[
        str,
        Field(..., min_length=1, description="目标精确缓存键（不做通配符匹配）"),
    ]

    @field_validator("db_name")
    @classmethod
    def validate_db_name(cls, value: str) -> str:
        if not value.strip():
            raise PydanticCustomError(
                "validation.infra.cache.connection", "目标 Redis 连接不能为空"
            )
        return value
