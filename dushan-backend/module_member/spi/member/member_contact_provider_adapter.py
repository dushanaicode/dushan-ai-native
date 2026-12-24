from __future__ import annotations

from typing import override

from framework.starter_di.public import Inject, service
from module_member.dal.mapper.user.member_user_mapper import MemberUserMapper
from module_system.spi.member.member_contact_provider import MemberContactProvider


@service(interface=MemberContactProvider)
class MemberContactProviderAdapter(MemberContactProvider):
    """向系统通知通道暴露会员联系方式。"""

    member_user_mapper: MemberUserMapper = Inject()

    @override
    async def get_member_user_mobile(self, user_id: int) -> str | None:
        """查询会员手机号。"""
        user = await self.member_user_mapper.select_by_id(user_id)
        return None if user is None else user.mobile

    @override
    async def get_member_user_email(self, user_id: int) -> str | None:
        """查询会员邮箱。"""
        user = await self.member_user_mapper.select_by_id(user_id)
        return None if user is None else user.email
