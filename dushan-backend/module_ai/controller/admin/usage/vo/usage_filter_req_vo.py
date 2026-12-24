import re
from datetime import datetime
from typing import Self

from pydantic import field_validator, model_validator

from framework.common.contracts import SnowflakeIdInput
from framework.common.schemas import BaseRequestVO


class UsageFilterReqVO(BaseRequestVO):
    start_time: datetime
    end_time: datetime
    user_id: SnowflakeIdInput | None = None
    model_id: SnowflakeIdInput | None = None

    @field_validator("start_time", "end_time", mode="before")
    @classmethod
    def utc_seconds(cls, value: str) -> str:
        if not isinstance(value, str) or not re.fullmatch(
            r"[0-9]{4}-[0-9]{2}-[0-9]{2}T[0-9]{2}:[0-9]{2}:[0-9]{2}", value
        ):
            raise ValueError("时间必须为 UTC 整秒")
        return value

    @model_validator(mode="after")
    def check_interval(self) -> Self:
        if self.start_time >= self.end_time:
            raise ValueError("结束时间须晚于开始时间")
        return self
