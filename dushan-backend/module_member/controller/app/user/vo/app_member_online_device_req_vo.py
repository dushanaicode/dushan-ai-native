from fastapi import Path
from fastapi.exceptions import RequestValidationError
from pydantic import ValidationError

from framework.common.contracts import SnowflakeIdInput
from framework.common.schemas import BaseRequestVO


class AppMemberOnlineDeviceReqVO(BaseRequestVO):
    """用户 App - 会员在线设备路径参数 Request VO。"""

    token_id: SnowflakeIdInput

    @classmethod
    async def from_path(cls, token_id: str = Path(alias="tokenId")) -> "AppMemberOnlineDeviceReqVO":
        """保留路径原始字符串，由 VO 一次性校验雪花编号。"""
        try:
            return cls(token_id=token_id)
        except ValidationError as error:
            raise RequestValidationError(
                [
                    {**item, "loc": ("path", *item["loc"])}
                    for item in error.errors(include_url=False, include_input=False)
                ]
            ) from error
