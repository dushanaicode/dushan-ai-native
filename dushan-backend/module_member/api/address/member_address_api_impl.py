from __future__ import annotations

from typing import override

from framework.starter_di.public import Inject, service
from module_member.api.address.dto.member_address_resp_dto import MemberAddressRespDTO
from module_member.api.address.member_address_api import MemberAddressApi
from module_member.service.address.member_address_service import MemberAddressService


@service(interface=MemberAddressApi)
class MemberAddressApiImpl(MemberAddressApi):
    """会员收件地址跨模块接口实现。"""

    address_service: MemberAddressService = Inject()

    @override
    async def get_address(self, address_id: int, user_id: int) -> MemberAddressRespDTO | None:
        """查询指定会员的单个收件地址并转换为跨模块 DTO。"""
        address = await self.address_service.get_address(user_id, address_id)
        if address is None:
            return None
        return MemberAddressRespDTO.model_validate(address)

    @override
    async def get_default_address(self, user_id: int) -> MemberAddressRespDTO | None:
        """查询指定会员的默认收件地址并转换为跨模块 DTO。"""
        address = await self.address_service.get_default_user_address(user_id)
        if address is None:
            return None
        return MemberAddressRespDTO.model_validate(address)
