from __future__ import annotations

from collections.abc import Mapping
from typing import Any, Protocol, runtime_checkable


@runtime_checkable
class WorkloadCapabilityProvider(Protocol):
    """由各业务模块登记本模块工作负载能力、受保护表与追加来源。"""

    def capabilities(self) -> Mapping[str, Mapping[str, Any]]:
        """返回能力名到声明（source、additional_sources、resources）的映射。"""
        ...

    def protected_resources(self) -> frozenset[str]:
        """返回需要数据权限豁免的受保护资源表名集合。"""
        ...

    def additional_capability_sources(self) -> Mapping[str, tuple[str, ...]]:
        """返回向既有能力追加的允许调用来源映射。"""
        ...
