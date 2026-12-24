from typing import Annotated

from pydantic import Field

from framework.common.contracts import SnowflakeIdStr
from framework.common.schemas import BaseVO


class MemberGroupSimpleRespVO(BaseVO):
    """管理后台 - 会员分组精简 Response VO。"""

    id: Annotated[SnowflakeIdStr, Field(..., description="分组编号")]
    name: Annotated[str, Field(..., description="分组名称")]
