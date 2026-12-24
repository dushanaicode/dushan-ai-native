from __future__ import annotations

from typing import Protocol, runtime_checkable

from module_member.controller.app.address.vo.app_address_create_req_vo import (
    AppAddressCreateReqVO,
)
from module_member.controller.app.address.vo.app_address_update_req_vo import (
    AppAddressUpdateReqVO,
)
from module_member.dal.dataobject.address.member_address_do import MemberAddressDO


@runtime_checkable
class MemberAddressService(Protocol):
    """会员收件地址业务接口。"""

    async def create_address(self, user_id: int, create_req_vo: AppAddressCreateReqVO) -> int:
        """创建归属当前会员的收件地址并返回编号。"""
        ...

    async def update_address(self, user_id: int, update_req_vo: AppAddressUpdateReqVO) -> None:
        """更新归属当前会员的收件地址。"""
        ...

    async def delete_address(self, user_id: int, address_id: int) -> None:
        """软删除归属当前会员的收件地址。"""
        ...

    async def get_address(self, user_id: int, address_id: int) -> MemberAddressDO | None:
        """按会员编号与地址编号查询收件地址。"""
        ...

    async def get_address_list(self, user_id: int) -> list[MemberAddressDO]:
        """查询指定会员的全部收件地址列表。"""
        ...

    async def get_default_user_address(self, user_id: int) -> MemberAddressDO | None:
        """查询指定会员的默认收件地址。"""
        ...
