from datetime import datetime

from pydantic import field_serializer

from module_ai.controller.admin.usage.vo.usage_record_vo import UsageRecordVO


class UsageRespVO(UsageRecordVO):
    error_text: str | None
    user_name: str | None
    model_name: str

    @field_serializer("create_time")
    def to_seconds(self, value: datetime) -> str:
        return value.isoformat(timespec="seconds")
