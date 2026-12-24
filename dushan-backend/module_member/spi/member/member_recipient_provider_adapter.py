from __future__ import annotations

from collections.abc import Collection
from typing import override

from framework.starter_di.public import Inject, service
from module_member.dal.mapper.user.member_user_mapper import MemberUserMapper
from module_system.spi.member.dto.member_recipient_dto import MemberRecipientDTO
from module_system.spi.member.member_recipient_provider import MemberRecipientProvider


@service(interface=MemberRecipientProvider)
class MemberRecipientProviderAdapter(MemberRecipientProvider):
    """向系统通知链路暴露会员收件人批量查询。"""

    member_user_mapper: MemberUserMapper = Inject()

    @override
    async def get_recipients_by_ids(self, user_ids: Collection[int]) -> list[MemberRecipientDTO]:
        """按会员编号集合批量查询有效会员收件人。"""
        if not user_ids:
            return []
        users = await self.member_user_mapper.select_by_ids(user_ids)
        return [MemberRecipientDTO.model_validate(user) for user in users]
