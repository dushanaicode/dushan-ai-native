from fastapi import APIRouter, Depends, Query

from framework.starter_di.public import DiDependency
from framework.starter_ip.public import AreaService, IpSettings
from framework.starter_security.public import SecurityRealm
from framework.starter_web.public import Result, RoutePolicy
from module_member.controller.admin.address.vo.address_list_req_vo import AddressListReqVO
from module_member.controller.admin.address.vo.address_resp_vo import AddressRespVO
from module_member.convert.address.member_address_convert import MemberAddressConvert
from module_member.service.address.member_address_service import MemberAddressService

member_address_controller = APIRouter(prefix="/address", tags=["Member - 会员收件地址"])


class MemberAddressController:
    """管理后台 - 会员收件地址查询控制器。"""

    @staticmethod
    @member_address_controller.get("/list", summary="获得指定会员的收件地址列表")
    @RoutePolicy(permissions=("member:user:query",), realm=SecurityRealm.ACCOUNT)
    async def get_address_list(
        req_vo: AddressListReqVO = Query(),
        address_service: MemberAddressService = Depends(DiDependency(MemberAddressService)),
        area_service: AreaService = Depends(DiDependency(AreaService)),
        ip_settings: IpSettings = Depends(DiDependency(IpSettings)),
    ) -> Result[list[AddressRespVO]]:
        """按会员编号查询收件地址列表并回填地区全称。"""
        addresses = await address_service.get_address_list(req_vo.user_id)
        area_name_map = (
            {
                area_id: area_service.format_area_path(area_id)
                for area_id in {item.area_id for item in addresses}
            }
            if ip_settings.enabled
            else {}
        )
        return Result.success(
            data=MemberAddressConvert.to_admin_resp_list(addresses, area_name_map)
        )
