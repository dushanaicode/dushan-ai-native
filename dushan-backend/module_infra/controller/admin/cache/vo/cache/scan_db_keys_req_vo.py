import re
from typing import Annotated, Any

from pydantic import Field, field_validator
from pydantic_core import PydanticCustomError

from framework.common.schemas import BaseRequestVO

_CURSOR_PATTERN = re.compile(r"^\d+$")
_MAX_SCAN_LIMIT = 5000


class ScanDbKeysReqVO(BaseRequestVO):
    """管理后台 - 扫描 DB 键列表 Request VO"""

    db_name: Annotated[
        str,
        Field(..., min_length=1, max_length=63, description="DB 配置名称"),
    ]
    pattern: Annotated[str, Field("*", min_length=1, description="匹配模式")]
    cursor: Annotated[str, Field("0", description="续扫游标，首次扫描传 '0'")]
    limit: Annotated[
        int,
        Field(_MAX_SCAN_LIMIT, ge=1, le=_MAX_SCAN_LIMIT, description="单次扫描条数上限（1-5000）"),
    ]

    @field_validator("db_name")
    @classmethod
    def validate_db_name(cls, value: str) -> str:
        if not value.strip():
            raise PydanticCustomError(
                "validation.infra.cache.connection", "目标 Redis 连接不能为空"
            )
        return value

    @field_validator("cursor")
    @classmethod
    def validate_cursor(cls, value: str) -> str:
        if not _CURSOR_PATTERN.fullmatch(value):
            raise PydanticCustomError(
                "validation.infra.cache.cursor", "扫描游标必须为非负整数字符串"
            )
        return value

    @field_validator("limit", mode="before")
    @classmethod
    def validate_limit(cls, value: Any) -> Any:
        if isinstance(value, bool):
            raise PydanticCustomError(
                "validation.infra.cache.limit", "扫描条数上限必须为 1 到 5000 的整数"
            )
        return value
