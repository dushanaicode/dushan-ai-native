from framework.starter_di.public import (
    Inject,
    service,
)
from module_system.service.user.admin_user_service import AdminUserService


@service
class AdminUserParseFunction:
    NAME = "get_admin_user_by_id"
    delegate: AdminUserService = Inject()

    async def apply(self, value):
        if value is None:
            return ""
        user_id = int(value)
        item = await self.delegate.get_user(user_id)
        if item is None:
            return f"未知用户({user_id})"
        return item.nickname if item.nickname else item.username
