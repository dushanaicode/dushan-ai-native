from __future__ import annotations

from typing import Protocol, runtime_checkable


@runtime_checkable
class RequestAccessExemptionProvider(Protocol):
    """由各业务模块登记只读写入检查的认证端点豁免清单。"""

    def exempt_requests(self) -> frozenset[tuple[str, str]]:
        """返回免于只读写入拦截的精确 (HTTP方法, 路径) 集合。"""
        ...
