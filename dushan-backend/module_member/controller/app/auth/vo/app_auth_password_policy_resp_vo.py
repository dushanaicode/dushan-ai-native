from typing import Annotated

from pydantic import Field

from framework.common.schemas import BaseVO
from framework.starter_security.public import PasswordEncoder


class AppAuthPasswordPolicyRespVO(BaseVO):
    """用户 App - 当前密码策略 Response VO。"""

    min_length: Annotated[int, Field(..., description="密码最少字符数")]
    max_bytes: Annotated[int, Field(..., description="密码最大 UTF-8 字节数")]
    model_config = {
        "json_schema_extra": {"examples": [{"minLength": 8, "maxBytes": PasswordEncoder.MAX_BYTES}]}
    }
