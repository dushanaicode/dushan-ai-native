from typing import Annotated

from pydantic import Field

from framework.common.contracts import SnowflakeIdStr
from framework.common.schemas import BaseVO


class AppAuthLoginRespVO(BaseVO):
    """用户 App - 会员登录 Response VO，刷新令牌只经 HttpOnly Cookie 下发。"""

    user_id: Annotated[SnowflakeIdStr, Field(..., description="会员用户编号")]
    access_token: Annotated[str, Field(..., description="访问令牌")]
    refresh_token: Annotated[str, Field(..., description="刷新令牌", exclude=True)]
    expires_time: Annotated[int, Field(..., description="访问令牌过期时间的毫秒级时间戳")]
    refresh_expires_time: Annotated[
        int, Field(..., description="刷新令牌过期时间的毫秒级时间戳", exclude=True)
    ]
    deletion_cancelled: Annotated[bool, Field(default=False, description="本次登录已撤销注销申请")]
    openid: Annotated[str | None, Field(default=None, description="社交用户 openid")]
    model_config = {
        "json_schema_extra": {
            "examples": [
                {
                    "userId": "1024",
                    "accessToken": "sample-member-token",
                    "expiresTime": 1765353600000,
                    "openid": None,
                }
            ]
        }
    }
