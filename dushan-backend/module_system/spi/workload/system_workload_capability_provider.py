from __future__ import annotations

from collections.abc import Mapping
from typing import Any, override

from framework.starter_di.public import service
from module_system.definitions.constants.workload_constants import WorkloadConstants
from module_system.spi.workload.workload_capability_provider import WorkloadCapabilityProvider


@service(providers=[WorkloadCapabilityProvider])
class SystemWorkloadCapabilityProvider(WorkloadCapabilityProvider):
    """登记系统与基础设施内置工作负载能力及受保护资源。"""

    @override
    def capabilities(self) -> Mapping[str, Mapping[str, Any]]:
        """返回系统与基础设施内置能力声明。"""
        return WorkloadConstants.CAPABILITIES

    @override
    def protected_resources(self) -> frozenset[str]:
        """返回内置受保护数据表名集合。"""
        return WorkloadConstants.PROTECTED

    @override
    def additional_capability_sources(self) -> Mapping[str, tuple[str, ...]]:
        """内置声明无需额外附加来源。"""
        return {}
