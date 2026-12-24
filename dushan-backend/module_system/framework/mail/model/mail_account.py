import codecs
from dataclasses import dataclass

from framework.common.exception import ConfigurationException


@dataclass
class MailAccount:
    """承载 SMTP 邮件账号、认证和 TLS 连接参数。"""

    host: str | None = None
    port: int | None = None
    auth: bool = False
    auth_mechanisms: str | None = None
    user: str | None = None
    password: str | None = None
    from_address: str | None = None
    display_name: str | None = None
    debug: bool = False
    charset: str = "utf-8"
    encode_filename: bool = True
    starttls_enable: bool = False
    ssl_enable: bool = False
    ssl_protocols: str | None = None
    timeout: int = 0
    connection_timeout: int = 0
    write_timeout: int = 0

    def __post_init__(self) -> None:
        """校验必填 SMTP 连接、编码与认证配置，并规范化可选发件人显示名。"""
        if not isinstance(self.host, str) or not self.host.strip():
            raise ConfigurationException(msg="SMTP 服务器主机未配置")
        self.host = self.host.strip()
        if type(self.port) is not int or not (1 <= self.port <= 65535):
            raise ConfigurationException(msg="SMTP 服务器端口配置无效")
        if not isinstance(self.from_address, str) or not self.from_address.strip():
            raise ConfigurationException(msg="SMTP 发件人地址未配置")
        if type(self.auth) is not bool:
            raise ConfigurationException(msg="SMTP 认证开关配置无效")
        if self.auth:
            if not isinstance(self.user, str) or not self.user.strip():
                raise ConfigurationException(msg="启用 SMTP 认证时必须显式配置用户名")
            if not isinstance(self.password, str) or self.password == "":
                raise ConfigurationException(msg="启用 SMTP 认证时必须显式配置密码")
        if not isinstance(self.charset, str) or not self.charset.strip():
            raise ConfigurationException(msg="SMTP 字符编码未配置")
        self.charset = self.charset.strip()
        try:
            codecs.lookup(self.charset)
        except LookupError as error:
            raise ConfigurationException(msg=f"SMTP 字符编码配置无效：{self.charset}") from error
        self.display_name = "" if self.display_name is None else self.display_name.strip()

    def __str__(self) -> str:
        """输出脱敏后的 SMTP 账号摘要，禁止暴露原始密码。"""
        pwd_str = "******" if self.password else ""
        return (
            f"MailAccount [host={self.host}, port={self.port}, auth={self.auth}, "
            f"user={self.user}, password={pwd_str}, from_address={self.from_address}, "
            f"charset={self.charset}, ssl_enable={self.ssl_enable}, "
            f"starttls_enable={self.starttls_enable}]"
        )
