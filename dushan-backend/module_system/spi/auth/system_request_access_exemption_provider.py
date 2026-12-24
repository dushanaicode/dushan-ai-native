from __future__ import annotations

from typing import override

from framework.starter_di.public import service
from module_system.spi.auth.request_access_exemption_provider import (
    RequestAccessExemptionProvider,
)
from module_system.spi.auth.system_request_access_provider import SystemRequestAccessProvider


@service(providers=[RequestAccessExemptionProvider])
class SystemRequestAccessExemptionProvider(RequestAccessExemptionProvider):
    """登记管理端内置的 17 条认证请求豁免路径。"""

    @override
    def exempt_requests(self) -> frozenset[tuple[str, str]]:
        """返回管理端固定认证白名单。"""
        return SystemRequestAccessProvider.AUTHENTICATION_REQUESTS
