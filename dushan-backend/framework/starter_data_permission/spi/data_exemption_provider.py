from typing import Literal, Protocol

from framework.starter_security.model.login_session import LoginSession
from framework.starter_security.model.workload_identity import WorkloadIdentity

DataOperation = Literal["select", "insert", "update", "delete"]


class DataExemptionProvider(Protocol):
    """服务端核验资源、动作和理由；不接受消息头声明的豁免。

    工作负载的表动作授权与受保护表的记录范围豁免分开判定：
    动作授权按真实表键（table.key）决定本次能力允许访问哪些表与动作，不扩大记录范围；
    记录范围豁免按受控行权限资源名（DataPermissionModel.resource）跳过受保护表的用户/部门过滤，
    Security 和 Database 边界仍然生效。
    """

    async def authorize(
        self,
        identity: LoginSession | WorkloadIdentity,
        resource: str,
        operation: DataOperation,
        reason: str,
    ) -> bool: ...

    async def workload_actions(
        self, identity: WorkloadIdentity, capability: str
    ) -> dict[str, frozenset[DataOperation]]:
        """列出本次能力允许访问的真实表键（table.key）及动作清单；空映射表示不授予任何表操作。"""
        ...

    async def workload_resources(
        self, identity: WorkloadIdentity, capability: str
    ) -> dict[str, frozenset[DataOperation]]:
        """列出本次能力所需的受控表记录范围豁免（按 DataPermissionModel.resource 组织），不汇总来源的其他能力。"""
        ...
