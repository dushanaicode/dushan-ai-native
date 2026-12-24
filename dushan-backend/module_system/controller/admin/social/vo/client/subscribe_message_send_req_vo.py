from pydantic import Field, field_validator

from framework.common.contracts import SnowflakeIdInput
from framework.common.enums import UserTypeEnum
from framework.common.schemas import BaseRequestVO


class SubscribeMessageSendReqVO(BaseRequestVO):
    user_id: SnowflakeIdInput = Field(description="订阅消息接收人编号")
    user_type: int = Field(description="接收人类型，参见 UserTypeEnum")
    template_title: str = Field(min_length=1)
    page: str | None = None
    messages: dict[str, str] | None = None

    @field_validator("user_type")
    @classmethod
    def validate_user_type(cls, value: int) -> int:
        return UserTypeEnum.from_code(value).code
