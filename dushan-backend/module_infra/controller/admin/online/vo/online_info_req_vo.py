import ipaddress
from typing import Annotated

from pydantic import Field, field_validator
from pydantic_core import PydanticCustomError

from framework.common.page import PageQuery


class OnlineInfoReqVO(PageQuery):
    """管理后台 - 在线用户分页列表 Request VO"""

    user_name: Annotated[str | None, Field(default=None, description="登录名称")]
    ipaddr: Annotated[str | None, Field(default=None, description="主机")]
    model_config = {
        "json_schema_extra": {"examples": [{"userName": "admin", "ipaddr": "192.168.1.1"}]}
    }

    @field_validator("ipaddr")
    @classmethod
    def _validate_ipaddr(cls, value: str | None) -> str | None:
        if value is None or value == "":
            return None
        try:
            return str(ipaddress.ip_address(value))
        except ValueError as error:
            raise PydanticCustomError(
                "validation.infra.online.ip_invalid", "主机 IP 地址格式不正确"
            ) from error
