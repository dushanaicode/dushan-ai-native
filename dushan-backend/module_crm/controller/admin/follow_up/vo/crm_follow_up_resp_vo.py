from datetime import date, datetime

from framework.common.contracts import SnowflakeIdStr
from framework.common.schemas import BaseVO


class CrmFollowUpRespVO(BaseVO):
    id: SnowflakeIdStr
    content: str
    next_follow_date: date | None
    create_time: datetime
