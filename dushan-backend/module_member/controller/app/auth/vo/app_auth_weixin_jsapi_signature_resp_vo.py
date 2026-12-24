from typing import Annotated

from pydantic import Field

from framework.common.schemas import BaseVO


class AppAuthWeixinJsapiSignatureRespVO(BaseVO):
    """用户 App - 微信公众号 JSAPI 签名 Response VO。"""

    app_id: Annotated[str | None, Field(default=None, description="微信公众号 appId")]
    nonce_str: Annotated[str | None, Field(default=None, description="随机串")]
    timestamp: Annotated[int | None, Field(default=None, description="时间戳")]
    url: Annotated[str | None, Field(default=None, description="签名 URL")]
    signature: Annotated[str | None, Field(default=None, description="签名")]
