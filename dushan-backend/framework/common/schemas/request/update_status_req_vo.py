from typing import cast

from pydantic import Field, field_validator

from framework.common.contracts.snowflake_id import SnowflakeIdInput
from framework.common.enums.status_enum import StatusEnum
from framework.common.schemas.base_request_vo import BaseRequestVO


class UpdateStatusReqVO(BaseRequestVO):
    id: SnowflakeIdInput
    status: int = Field(description="状态，参见 StatusEnum 枚举类")

    @field_validator("status", mode="before")
    @classmethod
    def validate_status(cls, value: object) -> int:
        return cast(int, StatusEnum.from_code(value).code)
