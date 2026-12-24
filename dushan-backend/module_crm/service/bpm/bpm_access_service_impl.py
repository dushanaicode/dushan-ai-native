from collections.abc import Collection

from framework.common.enums import StatusEnum
from framework.common.exception import ServiceException
from framework.starter_di.public import Inject, service
from framework.starter_security.public import (
    SecurityContext,
    SecurityErrorCodes,
    SecurityException,
    SecurityRealm,
)
from module_crm.definitions.constants.error_code_constants import ErrorCodeConstants as Errors
from module_crm.service.bpm.bpm_access_service import TERMINATE, BpmAccessService
from module_system.api.permission.permission_api import PermissionApi
from module_system.api.user.admin_user_api import AdminUserApi


@service(interface=BpmAccessService)
class BpmAccessServiceImpl(BpmAccessService):
    security: SecurityContext = Inject()
    users: AdminUserApi = Inject()
    permissions: PermissionApi = Inject()

    def account(self) -> int:
        session = self.security.require()
        if session.realm is not SecurityRealm.ACCOUNT or session.domain != "admin":
            raise SecurityException(SecurityErrorCodes.INVALID)
        return int(session.account_id)

    async def require(self, required: tuple[str, ...]) -> tuple[int, set[str]]:
        uid = self.account()
        codes = await self.permissions.get_user_permission_codes(uid)
        if not set(required) <= codes or uid not in await self.enabled([uid]):
            raise SecurityException(SecurityErrorCodes.DENIED)
        return uid, codes

    async def revision(self) -> int:
        return await self.permissions.current_revision()

    async def verify(self, revision: int) -> None:
        if revision != await self.permissions.lock_current_revision():
            raise ServiceException(Errors.AUTH_CHANGED)

    async def full_admin(self, uid: int, codes: set[str]) -> bool:
        return (
            set(TERMINATE) <= codes
            and await self.permissions.has_any_roles(uid, "super_admin")
            and (await self.permissions.get_dept_data_permission(uid)).all
        )

    async def enabled(self, ids: Collection[int]) -> dict[int, str]:
        return {
            u.id: u.nickname
            for u in await self.users.get_user_list(ids)
            if u.status == StatusEnum.ENABLE.code
        }

    async def eligible(self, ids: Collection[int], required: tuple[str, ...]) -> set[int]:
        enabled = await self.enabled(ids)
        return {
            uid
            for uid in enabled
            if set(required) <= await self.permissions.get_user_permission_codes(uid)
        }

    async def validate(self, ids: Collection[int], required: tuple[str, ...]) -> None:
        if ids and await self.eligible(ids, required) != set(ids):
            raise ServiceException(Errors.PARTICIPANT_INVALID)
