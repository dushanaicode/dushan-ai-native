from typing import Literal

from framework.common.schemas import BaseVO


class AppAuthSocialProviderRespVO(BaseVO):
    """用户 App - 已启用的社交登录渠道 Response VO。"""

    type: int
    name: str
    source: str
    mode: Literal["browser", "native"]
    code_parameter: str
