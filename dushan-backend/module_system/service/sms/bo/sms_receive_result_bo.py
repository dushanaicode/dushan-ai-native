from __future__ import annotations

from datetime import datetime

from pydantic import field_validator, model_validator

from framework.common.schemas import BaseBO


class SmsReceiveResultBO(BaseBO):
    id: int | None = None
    api_serial_no: str | None = None
    channel_id: int
    success: bool
    receive_time: datetime
    api_receive_code: str | None = None
    api_receive_msg: str | None = None

    @field_validator("api_serial_no", mode="after")
    @classmethod
    def _normalize_api_serial_no(cls, value: str | None) -> str | None:
        if value is None:
            return None
        stripped = value.strip()
        if len(stripped) > 255:
            raise ValueError("短信回执流水号不能超过 255 个字符")
        return stripped if stripped else None

    @model_validator(mode="after")
    def _validate_locator(self) -> SmsReceiveResultBO:
        has_id = self.id is not None and type(self.id) is int and self.id > 0
        has_serial = self.api_serial_no is not None
        if not has_id and not has_serial:
            raise ValueError("短信回执必须提供有效的日志编号或厂商流水号")
        if self.id is not None and not has_id:
            raise ValueError("短信回执日志编号必须为正整数")
        return self
