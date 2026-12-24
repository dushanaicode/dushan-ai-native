from __future__ import annotations

import hashlib
from collections.abc import Mapping, Sequence
from contextlib import asynccontextmanager
from datetime import datetime, timedelta, timezone
from typing import Any, override

from framework.starter_di.public import (
    ApplicationContext,
    Inject,
    post_construct_hook,
    service,
)
from framework.starter_security.public import (
    SecurityErrorCodes,
    SecurityException,
    SecurityService,
    SecuritySettings,
    WorkloadIdentity,
)
from module_system.config.system_settings import SystemSettings
from module_system.service.workload.system_workload_service import SystemWorkloadService
from module_system.spi.workload.system_workload_capability_provider import (
    SystemWorkloadCapabilityProvider,
)
from module_system.spi.workload.workload_capability_provider import WorkloadCapabilityProvider


@service(interface=SystemWorkloadService)
class SystemWorkloadServiceImpl(SystemWorkloadService):
    VALID_ACTIONS = frozenset({"select", "insert", "update", "delete"})

    settings: SystemSettings = Inject()
    security_settings: SecuritySettings = Inject()
    capability_providers: list[WorkloadCapabilityProvider] = Inject()

    def __init__(self):
        """校验内置能力声明，容器就绪后再汇总全部模块的工作负载能力。"""
        self._capabilities: dict[str, Mapping[str, Any]] = {}
        self._protected_resources: frozenset[str] = frozenset()
        self._capabilities_by_source: dict[str, frozenset[str]] = {}
        self._load_providers((SystemWorkloadCapabilityProvider(),))

    @post_construct_hook
    def load_capability_providers(self) -> None:
        """容器装配完成后合并全部已启用模块登记的工作负载能力。"""
        self._load_providers(self.capability_providers)

    def _load_providers(self, providers: Sequence[WorkloadCapabilityProvider]) -> None:
        """校验并重建工作负载能力、受保护表与调用来源索引。"""
        capabilities: dict[str, Mapping[str, Any]] = {}
        protected: set[str] = set()
        sources: dict[str, set[str]] = {}
        for provider in providers:
            for capability, definition in provider.capabilities().items():
                if capability in capabilities:
                    raise ValueError(f"工作负载能力重复声明：{capability}")
                source = definition["source"]
                additional_sources = definition["additional_sources"]
                if not capability or not source or source in additional_sources:
                    raise ValueError(f"工作负载能力来源声明无效：{capability}")
                for allowed_source in (source, *additional_sources):
                    if not allowed_source:
                        raise ValueError(f"工作负载能力来源为空：{capability}")
                    sources.setdefault(allowed_source, set()).add(capability)
                resources = definition["resources"]
                if not isinstance(resources, Mapping):
                    raise ValueError(f"工作负载资源声明无效：{capability}")
                for resource, actions in resources.items():
                    if (
                        not isinstance(resource, str)
                        or not resource.strip()
                        or resource != resource.strip()
                        or len(resource) > 256
                        or not isinstance(actions, frozenset)
                        or not actions
                        or not actions <= self.VALID_ACTIONS
                    ):
                        raise ValueError(f"工作负载资源动作声明无效：{capability}/{resource}")
                capabilities[capability] = definition
            protected.update(provider.protected_resources())
        for provider in providers:
            for capability, extra_sources in provider.additional_capability_sources().items():
                if capability not in capabilities:
                    raise ValueError(f"追加来源的目标能力未登记：{capability}")
                default_source = capabilities[capability]["source"]
                for extra_source in extra_sources:
                    if not extra_source or extra_source == default_source:
                        raise ValueError(f"工作负载能力追加来源声明无效：{capability}")
                    sources.setdefault(extra_source, set()).add(capability)
        self._capabilities = capabilities
        self._protected_resources = frozenset(protected)
        self._capabilities_by_source = {
            source: frozenset(items) for source, items in sources.items()
        }

    @override
    def get_capability(self, capability: str) -> Mapping[str, Any] | None:
        """返回已登记工作负载能力的声明，不存在时返回 None。"""
        return self._capabilities.get(capability)

    @override
    def is_protected_resource(self, resource: str) -> bool:
        """判断资源表名是否属于受保护数据权限表。"""
        return resource in self._protected_resources

    @override
    async def authenticate(self, source, *, application_id, domain, capability):
        """按服务端登记的来源和能力认证后台身份。"""
        credential = self.settings.workload_credential
        if credential is None or len(credential.get_secret_value()) < 32:
            raise SecurityException(SecurityErrorCodes.CONFIGURATION)
        if (
            application_id != self.security_settings.application_id
            or domain not in self.security_settings.domains
        ):
            raise SecurityException(SecurityErrorCodes.INVALID)
        if source not in self._capabilities_by_source:
            raise SecurityException(SecurityErrorCodes.DENIED, detail=f"未登记的来源：{source}")
        if capability not in self._capabilities_by_source[source]:
            raise SecurityException(
                SecurityErrorCodes.DENIED, detail=f"来源 {source} 不支持该能力：{capability}"
            )
        service_id = hashlib.sha256(credential.get_secret_value().encode()).hexdigest()
        return WorkloadIdentity(
            application_id=application_id,
            domain=domain,
            service_id=service_id,
            audience=source,
            capabilities=self._capabilities_by_source[source],
            expires_at=datetime.now(timezone.utc) + timedelta(minutes=5),
        )

    @override
    @asynccontextmanager
    async def scope(self, capability: str):
        """SecurityService 只在运行期查找：它的构造依赖 TokenProvider → OAuth2TokenServiceImpl →
        本服务，改为 Inject 会让 DI 启动时成环，因此要求 di.lookup_enabled 保持开启。
        """
        security = ApplicationContext.lookup(SecurityService)
        definition = self._capabilities.get(capability)
        if definition is None:
            raise SecurityException(SecurityErrorCodes.DENIED, detail=f"未登记的能力：{capability}")
        async with security.authorized_workload(
            definition["source"],
            capability=capability,
        ):
            yield
