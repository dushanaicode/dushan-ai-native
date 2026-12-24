from typing import Literal, Protocol, runtime_checkable

from module_pay.config.alipay_settings import AlipaySettings
from module_pay.config.wechat_settings import WechatSettings


@runtime_checkable
class CredentialValidator(Protocol):
    """适配器在启动期按引用加载并校验密钥。错误只报告配置字段路径。"""

    product: Literal["WX_NATIVE", "ALI_PC"]

    async def validate_credentials(self, credential: WechatSettings | AlipaySettings) -> None: ...
