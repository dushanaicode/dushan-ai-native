from typing import Annotated

from pydantic import Field

from framework.common.schemas import BaseVO


class CacheKeyScanRespVO(BaseVO):
    """管理后台 - Redis 键扫描结果 Response VO"""

    keys: Annotated[list[str], Field(default_factory=list, description="本次扫描返回的键列表")]
    cursor: Annotated[str, Field(..., description="下一次续扫游标，'0' 表示已扫描完成")]
    truncated: Annotated[bool, Field(..., description="是否因达到本次上限而截断，需凭游标继续扫描")]
    limit: Annotated[int, Field(..., description="本次扫描条数上限")]
