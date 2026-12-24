from typing import Annotated, Any

from pydantic import Field, field_validator

from framework.common.schemas import BaseRequestVO
from framework.common.validator import URL, NotEmpty, validate_field


class AppAuthWeixinJsapiSignatureReqVO(BaseRequestVO):
    """用户 App - 微信 JSAPI 签名 Request VO。"""

    url: Annotated[str, Field(..., description="访问页面的完整 URL")]
    model_config = {
        "json_schema_extra": {"examples": [{"url": "https://app.example.com/pages/home"}]}
    }

    @field_validator("url", mode="before")
    @classmethod
    def _validate_url(cls, v: Any) -> Any:
        validate_field(
            "validation.member.signature_url_required",
            NotEmpty.require_not_empty,
            field_name="url",
            value=v,
            error_msg="签名 URL 不能为空",
        )
        validate_field(
            "validation.member.signature_url_invalid",
            URL.require_url,
            field_name="url",
            value=v,
            error_msg="签名 URL 格式不正确",
        )
        return v
