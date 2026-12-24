from __future__ import annotations

from datetime import datetime
from typing import Protocol, runtime_checkable


@runtime_checkable
class SmsCodeService(Protocol):
    async def clean_sms_records(self, cutoff: datetime, batch_size: int) -> int: ...

    async def send_sms_code(self, req_dto, *, deliver: bool = True) -> int: ...

    async def use_sms_code(self, req_dto) -> None: ...

    async def validate_sms_code(self, req_dto) -> None: ...
