from __future__ import annotations

from typing import override

from framework.starter_data_permission.public import (
    DataExemptionProvider,
    DataPermissionErrorCodes,
    DataPermissionException,
)
from framework.starter_data_permission.spi.data_exemption_provider import DataOperation
from framework.starter_di.public import (
    Inject,
    service,
)
from framework.starter_security.public import (
    LoginSession,
    WorkloadIdentity,
)
from module_system.service.workload.system_workload_service import SystemWorkloadService


@service(interface=DataExemptionProvider)
class SystemDataExemptionProvider(DataExemptionProvider):
    workloads: SystemWorkloadService = Inject()

    @override
    async def workload_actions(
        self, identity: WorkloadIdentity, capability: str
    ) -> dict[str, frozenset[DataOperation]]:
        """只提供当前工作负载单项能力允许访问的全部真实表动作清单，拒绝未授权或未登记能力。"""
        if capability not in identity.capabilities:
            raise DataPermissionException(DataPermissionErrorCodes.DENIED)
        definition = self.workloads.get_capability(capability)
        if definition is None:
            raise DataPermissionException(DataPermissionErrorCodes.DENIED)
        return dict(definition["resources"])

    @override
    async def workload_resources(
        self, identity: WorkloadIdentity, capability: str
    ) -> dict[str, frozenset[DataOperation]]:
        """只提供当前工作负载单项能力声明的受保护资源。"""
        if capability not in identity.capabilities:
            return {}
        definition = self.workloads.get_capability(capability)
        if definition is None:
            return {}
        return {
            resource: actions
            for resource, actions in definition["resources"].items()
            if self.workloads.is_protected_resource(resource)
        }

    @override
    async def authorize(
        self,
        identity: LoginSession | WorkloadIdentity,
        resource: str,
        operation: DataOperation,
        reason: str,
    ) -> bool:
        """仅允许工作负载豁免其已登记能力声明的资源动作。"""
        if not isinstance(identity, WorkloadIdentity) or reason not in identity.capabilities:
            return False
        definition = self.workloads.get_capability(reason)
        if definition is None:
            return False
        resources = definition["resources"]
        return resource in resources and operation in resources[resource]
