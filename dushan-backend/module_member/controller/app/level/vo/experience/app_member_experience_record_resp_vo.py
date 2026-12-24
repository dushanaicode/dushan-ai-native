from datetime import datetime
from typing import Annotated

from pydantic import Field

from framework.common.schemas import BaseVO


class AppMemberExperienceRecordRespVO(BaseVO):
    """用户 App - 会员经验记录 Response VO。"""

    title: Annotated[str, Field(..., description="标题")]
    experience: Annotated[int, Field(..., description="变动经验")]
    description: Annotated[str, Field(..., description="描述")]
    create_time: Annotated[datetime, Field(..., description="创建时间")]
