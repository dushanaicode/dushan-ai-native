from typing import Annotated, Literal

from pydantic import Field, field_validator
from pydantic_core import PydanticCustomError

from framework.common.schemas import BaseRequestVO


class ClearCacheAllReqVO(BaseRequestVO):
    """管理后台 - 清除指定 Redis 连接当前库缓存 Request VO"""

    db_name: Annotated[
        str,
        Field(..., min_length=1, max_length=63, description="目标 Redis DB 配置名称"),
    ]
    confirmation: Annotated[
        Literal["CLEAR"],
        Field(..., description="高风险整库清空确认词，必须为 CLEAR"),
    ]

    @field_validator("db_name")
    @classmethod
    def validate_db_name(cls, value: str) -> str:
        if not value.strip():
            raise PydanticCustomError(
                "validation.infra.cache.connection", "目标 Redis 连接不能为空"
            )
        return value
