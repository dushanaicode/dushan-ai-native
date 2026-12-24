import re
from typing import Annotated, Any

from pydantic import Field, field_validator
from pydantic_core import PydanticCustomError

from framework.common.page import PageQuery

_CURSOR_PATTERN = re.compile(r"^\d+$")
_MAX_SCAN_LIMIT = 5000


class CacheKeysReqVO(PageQuery):
    """管理后台 - 缓存键名列表 Request VO"""

    key_prefix: Annotated[str, Field(..., min_length=1, description="缓存前缀")]
    cursor: Annotated[str, Field("0", description="续扫游标，首次扫描传 '0'")]
    limit: Annotated[
        int,
        Field(_MAX_SCAN_LIMIT, ge=1, le=_MAX_SCAN_LIMIT, description="单次扫描条数上限（1-5000）"),
    ]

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
