from __future__ import annotations

from typing import Protocol, runtime_checkable

from module_member.api.address.dto.member_address_resp_dto import MemberAddressRespDTO


@runtime_checkable
class MemberAddressApi(Protocol):
    """会员收件地址跨模块接口。"""

    async def get_address(self, address_id: int, user_id: int) -> MemberAddressRespDTO | None:
        """按地址编号与归属会员编号查询收件地址，不存在或非本人时返回 None。"""
        ...

    async def get_default_address(self, user_id: int) -> MemberAddressRespDTO | None:
        """查询指定会员的默认收件地址，未设置时返回 None。"""
        ...
