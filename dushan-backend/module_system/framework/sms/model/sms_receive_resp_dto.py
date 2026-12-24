from __future__ import annotations

from datetime import datetime

from pydantic import Field, StrictBool, field_validator, model_validator

from framework.common.schemas import BaseDTO


class SmsReceiveRespDTO(BaseDTO):
    """消息接收 Response DTO"""

    success: StrictBool
    error_code: str | None = Field(default=None)
    error_msg: str | None = Field(default=None)
    mobile: str | None = Field(default=None)
    receive_time: datetime
    serial_no: str | None = Field(default=None)
    log_id: int | None = Field(default=None)

    @field_validator("serial_no", mode="after")
    @classmethod
    def _normalize_serial_no(cls, value: str | None) -> str | None:
        if value is None:
            return None
        stripped = value.strip()
        return stripped if stripped else None

    @model_validator(mode="after")
    def _validate_locator(self) -> SmsReceiveRespDTO:
        has_log_id = self.log_id is not None and type(self.log_id) is int and self.log_id > 0
        has_serial = self.serial_no is not None
        if not has_log_id and not has_serial:
            raise ValueError("短信回执缺少有效的日志编号或厂商流水号")
        if self.log_id is not None and not has_log_id:
            raise ValueError("短信回执日志编号必须为正整数")
        return self
