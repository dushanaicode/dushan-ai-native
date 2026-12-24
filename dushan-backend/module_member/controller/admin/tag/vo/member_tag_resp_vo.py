from datetime import datetime
from typing import Annotated

from pydantic import Field

from framework.common.contracts import SnowflakeIdStr
from framework.common.schemas import BaseVO


class MemberTagRespVO(BaseVO):
    """管理后台 - 会员标签 Response VO。"""

    id: Annotated[SnowflakeIdStr, Field(..., description="标签编号")]
    name: Annotated[str, Field(..., description="标签名称")]
    create_time: Annotated[datetime, Field(..., description="创建时间")]
