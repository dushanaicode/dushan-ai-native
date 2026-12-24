from __future__ import annotations

from typing import override

from framework.common.exception import (
    GlobalErrorCodeConstants,
    ServiceException,
)
from framework.starter_di.public import (
    ApplicationContext,
    service,
)
from module_system.service.member.member_service import MemberService
from module_system.spi.member.member_contact_provider import MemberContactProvider


@service(interface=MemberService)
class MemberServiceImpl(MemberService):
    """通过可选 SPI 转发会员联系方式查询；会员模块未启用时明确报告不可用。"""

    @staticmethod
    def _require_contact_provider() -> MemberContactProvider:
        """从当前应用容器解析可选的会员联系方式提供者。"""
        provider = ApplicationContext.current().container.get_optional(MemberContactProvider)
        if provider is None:
            raise ServiceException(
                GlobalErrorCodeConstants.SERVICE_UNAVAILABLE,
                msg="会员模块尚未接入",
                message_key="system.user.member_unavailable",
            )
        return provider

    @override
    async def get_member_user_mobile(self, id: int) -> str | None:
        """查询会员手机号。"""
        return await self._require_contact_provider().get_member_user_mobile(id)

    @override
    async def get_member_user_email(self, id: int) -> str | None:
        """查询会员邮箱。"""
        return await self._require_contact_provider().get_member_user_email(id)
