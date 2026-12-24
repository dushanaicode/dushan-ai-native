from __future__ import annotations

from collections.abc import Collection
from typing import Protocol, runtime_checkable

from module_system.spi.member.dto.member_recipient_dto import MemberRecipientDTO


@runtime_checkable
class MemberRecipientProvider(Protocol):
    """由会员模块实现，向系统通知链路提供会员收件人批量查询。"""

    async def get_recipients_by_ids(self, user_ids: Collection[int]) -> list[MemberRecipientDTO]:
        """按会员编号集合批量查询有效会员收件人。"""
        ...
