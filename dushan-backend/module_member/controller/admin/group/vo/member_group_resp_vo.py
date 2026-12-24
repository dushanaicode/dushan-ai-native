from datetime import datetime
from typing import Annotated

from pydantic import Field

from framework.common.contracts import SnowflakeIdStr
from framework.common.schemas import BaseVO


class MemberGroupRespVO(BaseVO):
    """管理后台 - 会员分组 Response VO。"""

    id: Annotated[SnowflakeIdStr, Field(..., description="分组编号")]
    name: Annotated[str, Field(..., description="分组名称")]
    remark: Annotated[str | None, Field(default=None, description="备注")]
    status: Annotated[int, Field(..., description="状态，参见 StatusEnum")]
    create_time: Annotated[datetime, Field(..., description="创建时间")]
