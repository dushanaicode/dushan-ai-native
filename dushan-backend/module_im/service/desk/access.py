from datetime import UTC, datetime

from framework.common.exception import ServiceException
from framework.starter_database.public import SessionProvider
from framework.starter_di.public import Inject, service
from framework.starter_security.public import (
    SecurityContext,
    SecurityErrorCodes,
    SecurityException,
    SecurityRealm,
    SecurityService,
)
from module_im.dal.dataobject.im_agent_state_do import ImAgentStateDO
from module_im.dal.dataobject.im_service_session_do import ImServiceSessionDO
from module_im.dal.mapper.im_agent_state_mapper import ImAgentStateMapper
from module_im.dal.mapper.im_service_session_mapper import ImServiceSessionMapper
from module_im.definitions.constants.error_code_constants import ErrorCodeConstants as Errors
from module_im.definitions.constants.im_constants import ImConstants
from module_im.framework.websocket.im_gateway_publisher import ImGatewayPublisher
from module_member.api.user.member_user_api import MemberUserApi
from module_system.api.permission.permission_api import PermissionApi
from module_system.api.user.admin_user_api import AdminUserApi


def now() -> datetime:
    return datetime.now(UTC).replace(tzinfo=None)


def iso(value: datetime) -> str:
    return value.replace(tzinfo=UTC).isoformat(timespec="seconds")


@service
class ServiceAccess:
    database: SessionProvider = Inject()
    security: SecurityContext = Inject()
    execution: SecurityService = Inject()
    tags: ImGatewayPublisher = Inject()
    members: MemberUserApi = Inject()
    users: AdminUserApi = Inject()
    permissions: PermissionApi = Inject()
    agents: ImAgentStateMapper = Inject()
    sessions: ImServiceSessionMapper = Inject()

    def account(self, domain: str) -> int:
        identity = self.security.require()
        if identity.realm is not SecurityRealm.ACCOUNT or identity.domain != domain:
            raise SecurityException(SecurityErrorCodes.INVALID)
        return int(identity.account_id)

    def family(self) -> str:
        return self.tags.family_tag(self.security.require().family_id)

    async def member(self, member_id: int) -> None:
        if member_id not in await self.members.eligible_service_ids([member_id]):
            raise ServiceException(Errors.CONVERSATION_UNAVAILABLE)

    async def eligibility(self, agent_id: int) -> tuple[int, str | None]:
        # 跨部门只查指定员工的接待资格与公开称谓，不暴露员工目录。
        async def eligible():
            async with self.database.transaction():
                revision = await self.permissions.current_revision()
                name = await self.users.enabled_display_name(agent_id)
                if name is None or not await self.permissions.has_any_permissions(
                    agent_id, ImConstants.SERVE
                ):
                    return revision, None
                return revision, name

        return await self.execution.run_workload(
            "module_im", eligible, capability="im.service.eligibility", domain="admin"
        )

    async def require_agent(self, agent_id: int) -> tuple[int, str]:
        revision, name = await self.eligibility(agent_id)
        if name is None:
            raise ServiceException(Errors.AGENT_UNAVAILABLE)
        return revision, name

    async def caller_revision(self) -> int | None:
        # 会员没有客服席位。客服在占用业务连接前独立核对资格。
        if self.security.require().domain == "member":
            return None
        revision, _ = await self.require_agent(self.account("admin"))
        return revision

    async def verify_revision(self, expected: int | None) -> None:
        # 写入路径在拿到全部归属锁后才建立读视图，复用当前事务的主库连接。
        if expected != await self.permissions.current_revision():
            raise ServiceException(Errors.AGENT_UNAVAILABLE)

    def on_shift(self, agent: ImAgentStateDO | None) -> bool:
        return (
            agent is not None
            and agent.accepting
            and agent.lease_until > now()
            and agent.family_tag == self.family()
        )

    async def require_shift(
        self, revision: int | None, version: int | None = None, *, lock: bool = False
    ) -> ImAgentStateDO:
        account = self.account("admin")
        agent = await self.agents.find(account, lock=lock)
        self.check_shift(agent, version)
        await self.verify_revision(revision)
        return agent

    def check_shift(self, agent: ImAgentStateDO | None, version: int | None) -> None:
        if not self.on_shift(agent) or (version is not None and version != agent.lease_version):
            raise ServiceException(Errors.LEASE_EXPIRED)

    async def readable(
        self,
        conversation_id: int,
        revision: int | None,
        *,
        write: bool = False,
        lease: int | None = None,
    ) -> ImServiceSessionDO:
        row = await self.sessions.find(
            ImServiceSessionDO.conversation_id == conversation_id, lock=write
        )
        if row is None:
            raise ServiceException(Errors.CONVERSATION_UNAVAILABLE)
        await self.check_readable(row, revision, write=write, lease=lease)
        return row

    async def check_readable(
        self,
        row: ImServiceSessionDO,
        revision: int | None,
        *,
        write: bool = False,
        lease: int | None = None,
    ) -> None:
        identity = self.security.require()
        account = self.account(identity.domain)
        if identity.domain == "member":
            if row.member_id != account:
                raise ServiceException(Errors.CONVERSATION_UNAVAILABLE)
        elif identity.domain == "admin":
            if row.state != "serving" or row.current_agent_id != account:
                raise ServiceException(Errors.CONVERSATION_UNAVAILABLE)
            await self.require_shift(revision, lease, lock=write)
        else:
            raise SecurityException(SecurityErrorCodes.INVALID)
        await self.member(row.member_id)
