from collections.abc import Mapping

from module_member.controller.admin.address.vo.address_resp_vo import AddressRespVO
from module_member.controller.app.address.vo.app_address_resp_vo import AppAddressRespVO
from module_member.dal.dataobject.address.member_address_do import MemberAddressDO


class MemberAddressConvert:
    """会员收件地址视图转换器。"""

    @staticmethod
    def to_app_resp(address: MemberAddressDO, area_name: str | None) -> AppAddressRespVO:
        """将收件地址实体与地区全称拼装为 App 端响应 VO。"""
        resp = AppAddressRespVO.model_validate(address)
        resp.area_name = area_name
        return resp

    @staticmethod
    def to_app_resp_list(
        addresses: list[MemberAddressDO], area_name_map: Mapping[int, str | None]
    ) -> list[AppAddressRespVO]:
        """批量转换为 App 端收件地址响应列表。"""
        return [
            MemberAddressConvert.to_app_resp(address, area_name_map.get(address.area_id))
            for address in addresses
        ]

    @staticmethod
    def to_admin_resp_list(
        addresses: list[MemberAddressDO], area_name_map: Mapping[int, str | None]
    ) -> list[AddressRespVO]:
        """批量转换为管理后台收件地址响应列表。"""
        items: list[AddressRespVO] = []
        for address in addresses:
            resp = AddressRespVO.model_validate(address)
            resp.area_name = area_name_map.get(address.area_id)
            items.append(resp)
        return items
