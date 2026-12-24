from __future__ import annotations

from typing import Literal

from framework.common.schemas import BaseDTO


class SocialLoginProviderRespDTO(BaseDTO):
    """社交登录渠道跨模块响应 DTO。"""

    type: int
    name: str
    source: str
    mode: Literal["browser", "native"]
    code_parameter: str
