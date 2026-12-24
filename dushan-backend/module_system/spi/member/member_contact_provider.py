from __future__ import annotations

from typing import Protocol, runtime_checkable


@runtime_checkable
class MemberContactProvider(Protocol):
    """由会员模块实现，向系统通知通道提供会员联系方式。"""

    async def get_member_user_mobile(self, user_id: int) -> str | None:
        """获取会员手机号。"""
        ...

    async def get_member_user_email(self, user_id: int) -> str | None:
        """获取会员邮箱。"""
        ...
