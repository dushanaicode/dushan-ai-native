from typing import Annotated

from pydantic import Field, field_validator
from pydantic_core import PydanticCustomError

from framework.common.contracts import (
    SnowflakeIdInput,
)
from framework.common.schemas import BaseRequestVO


class FileListObjectsReqVO(BaseRequestVO):
    """管理后台 - 文件管理 列举对象请求 VO"""

    config_id: Annotated[SnowflakeIdInput, Field(..., description="存储配置 ID")]
    prefix: Annotated[str, Field(default="", description="目录前缀")]
    delimiter: Annotated[str, Field(default="/", description="分隔符")]
    marker: Annotated[str | None, Field(default=None, description="续页游标")]
    max_keys: Annotated[int, Field(default=1000, ge=1, le=1000, description="单页最大返回条数")]

    @field_validator("marker")
    @classmethod
    def _validate_marker(cls, value: str | None) -> str | None:
        if value is None or value == "":
            return None
        if not value.strip():
            raise PydanticCustomError(
                "validation.infra.file.invalid_cursor", "目录续页游标格式无效"
            )
        return value
