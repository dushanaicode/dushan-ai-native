import asyncio
import ipaddress
import re
import socket
from urllib.parse import urlsplit

import httpx

from framework.starter_ai.definitions.constants.ai_error_codes import AiErrorCodes
from framework.starter_ai.exception.ai_exception import AiException


class AiNetworkGuard:
    """每次发送都验证整个地址集。内网白名单只授权精确源，不豁免 IP 检查。"""

    _private = tuple(
        ipaddress.ip_network(cidr)
        for cidr in (
            "10.0.0.0/8",
            "172.16.0.0/12",
            "192.168.0.0/16",
            "fc00::/7",
        )
    )

    def __init__(self, private_origins: list[str]) -> None:
        self._origins = frozenset(private_origins)

    @staticmethod
    def normalize(value: str, *, origin: bool) -> str:
        """先检验原始路径，避免 URL 库归一化掉多义片段。"""
        if len(value) > 255 or re.search(r"[\s\x00-\x1f\x7f\\@%?#*]", value):
            raise ValueError("模型地址非法")
        parts = urlsplit(value)
        if (
            parts.scheme not in {"https", "http"}
            or not parts.hostname
            or parts.netloc.endswith(":")
            or parts.port == 0
        ):
            raise ValueError("模型源非法")
        if origin and parts.path:
            raise ValueError("内网源不能含路径")
        if not re.fullmatch(r"(?:/[A-Za-z0-9._~-]+)*/?", parts.path) or any(
            part in {".", ".."} for part in parts.path.split("/")
        ):
            raise ValueError("模型基路径非法")
        try:
            url = httpx.URL(value)
        except httpx.InvalidURL:
            raise ValueError("模型地址非法") from None
        host = url.raw_host.decode("ascii")
        if ":" in host:
            host = f"[{ipaddress.IPv6Address(host).compressed}]"
        elif len(host) > 253 or any(
            not re.fullmatch(r"[a-z0-9](?:[a-z0-9-]{0,61}[a-z0-9])?", label)
            for label in host.split(".")
        ):
            raise ValueError("模型主机名非法")
        port = "" if url.port is None else f":{url.port}"
        return f"{url.scheme}://{host}{port}{parts.path.rstrip('/')}"

    @classmethod
    def _address(cls, value: str, private: bool) -> str:
        ip = ipaddress.ip_address(value)
        if isinstance(ip, ipaddress.IPv6Address) and ip.ipv4_mapped is not None:
            ip = ip.ipv4_mapped
        if private:
            allowed = any(ip in net for net in cls._private)
        else:
            allowed = (
                ip.is_global
                and not ip.is_multicast
                and not ip.is_reserved
                and not ip.is_loopback
                and not ip.is_link_local
                and str(ip) != "168.63.129.16"
            )
            if isinstance(ip, ipaddress.IPv6Address):
                allowed = (
                    allowed
                    and ip in ipaddress.ip_network("2000::/3")
                    and ip.sixtofour is None
                    and ip.teredo is None
                )
        if not allowed:
            raise AiException(AiErrorCodes.DESTINATION_DENIED)
        return str(ip)

    @classmethod
    def base_url(cls, value: str) -> httpx.URL:
        try:
            return httpx.URL(cls.normalize(value, origin=False))
        except (ValueError, httpx.InvalidURL):
            raise AiException(AiErrorCodes.DESTINATION_DENIED) from None

    async def addresses(self, url: httpx.URL) -> tuple[str, ...]:
        private = str(url.copy_with(path="")) in self._origins
        if not private and url.scheme != "https":
            raise AiException(AiErrorCodes.DESTINATION_DENIED)
        host = url.raw_host.decode("ascii")
        try:
            literal = ipaddress.ip_address(host)
        except ValueError:
            try:
                records = await asyncio.get_running_loop().getaddrinfo(
                    host, url.port, type=socket.SOCK_STREAM
                )
            except UnicodeError:
                raise AiException(AiErrorCodes.DESTINATION_DENIED) from None
            addresses = {self._address(record[4][0], private) for record in records}
            if not addresses:
                raise AiException(AiErrorCodes.DESTINATION_DENIED)
            return tuple(sorted(addresses))
        return (self._address(str(literal), private),)
