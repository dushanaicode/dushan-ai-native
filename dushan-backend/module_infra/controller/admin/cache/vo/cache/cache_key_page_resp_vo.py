from typing import Annotated

from pydantic import Field

from framework.common.page import PageResult


class CacheKeyPageRespVO(PageResult[str]):
    """管理后台 - 缓存分组键名分页结果 Response VO（含扫描截断与续扫游标）"""

    cursor: Annotated[str, Field(..., description="下一次续扫游标，'0' 表示已扫描完成")]
    truncated: Annotated[bool, Field(..., description="是否因达到本次上限而截断，需凭游标继续扫描")]
    limit: Annotated[int, Field(..., description="本次扫描条数上限")]
