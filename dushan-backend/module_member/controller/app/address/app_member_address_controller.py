from fastapi import APIRouter, Depends, Query

from framework.common.contracts import SnowflakeIdStr
from framework.common.exception import ServiceException
from framework.common.schemas.request import IdReqVO
from framework.starter_di.public import DiDependency
from framework.starter_ip.public import AreaService, IpSettings
from framework.starter_security.public import SecurityContext, SecurityRealm
from framework.starter_web.public import Result, RoutePolicy
from module_member.controller.app.address.vo.app_address_create_req_vo import (
    AppAddressCreateReqVO,
)
from module_member.controller.app.address.vo.app_address_resp_vo import AppAddressRespVO
from module_member.controller.app.address.vo.app_address_update_req_vo import (
    AppAddressUpdateReqVO,
)
from module_member.convert.address.member_address_convert import MemberAddressConvert
from module_member.definitions.constants.error_code_constants import ErrorCodeConstants
from module_member.service.address.member_address_service import MemberAddressService

app_member_address_controller = APIRouter(prefix="/address", tags=["用户 App - 会员收件地址"])


class AppMemberAddressController:
    """用户 App 端会员收件地址控制器。"""

    @staticmethod
    @app_member_address_controller.post("/create", summary="创建收件地址")
    @RoutePolicy(domain="member", realm=SecurityRealm.ACCOUNT)
    async def create_address(
        create_req_vo: AppAddressCreateReqVO,
        address_service: MemberAddressService = Depends(DiDependency(MemberAddressService)),
        security: SecurityContext = Depends(DiDependency(SecurityContext)),
    ) -> Result[SnowflakeIdStr]:
        """创建归属当前登录会员的收件地址并返回雪花编号。"""
        user_id = int(security.require().account_id)
        address_id = await address_service.create_address(user_id, create_req_vo)
        return Result.success(data=address_id)

    @staticmethod
    @app_member_address_controller.put("/update", summary="更新收件地址")
    @RoutePolicy(domain="member", realm=SecurityRealm.ACCOUNT)
    async def update_address(
        update_req_vo: AppAddressUpdateReqVO,
        address_service: MemberAddressService = Depends(DiDependency(MemberAddressService)),
        security: SecurityContext = Depends(DiDependency(SecurityContext)),
    ) -> Result[bool]:
        """更新当前登录会员的收件地址。"""
        user_id = int(security.require().account_id)
        await address_service.update_address(user_id, update_req_vo)
        return Result.success(data=True)

    @staticmethod
    @app_member_address_controller.delete("/delete", summary="删除收件地址")
    @RoutePolicy(domain="member", realm=SecurityRealm.ACCOUNT)
    async def delete_address(
        req_vo: IdReqVO = Query(),
        address_service: MemberAddressService = Depends(DiDependency(MemberAddressService)),
        security: SecurityContext = Depends(DiDependency(SecurityContext)),
    ) -> Result[bool]:
        """软删除当前登录会员的收件地址。"""
        user_id = int(security.require().account_id)
        await address_service.delete_address(user_id, req_vo.id)
        return Result.success(data=True)

    @staticmethod
    @app_member_address_controller.get("/get", summary="获得收件地址详情")
    @RoutePolicy(domain="member", realm=SecurityRealm.ACCOUNT)
    async def get_address(
        req_vo: IdReqVO = Query(),
        address_service: MemberAddressService = Depends(DiDependency(MemberAddressService)),
        area_service: AreaService = Depends(DiDependency(AreaService)),
        ip_settings: IpSettings = Depends(DiDependency(IpSettings)),
        security: SecurityContext = Depends(DiDependency(SecurityContext)),
    ) -> Result[AppAddressRespVO]:
        """查询当前登录会员的单条收件地址，不存在或非本人时抛出 ADDRESS_NOT_EXISTS。"""
        user_id = int(security.require().account_id)
        address = await address_service.get_address(user_id, req_vo.id)
        if address is None:
            raise ServiceException(ErrorCodeConstants.ADDRESS_NOT_EXISTS)
        area_name = area_service.format_area_path(address.area_id) if ip_settings.enabled else None
        return Result.success(data=MemberAddressConvert.to_app_resp(address, area_name))

    @staticmethod
    @app_member_address_controller.get("/get-default", summary="获得默认收件地址")
    @RoutePolicy(domain="member", realm=SecurityRealm.ACCOUNT)
    async def get_default_user_address(
        address_service: MemberAddressService = Depends(DiDependency(MemberAddressService)),
        area_service: AreaService = Depends(DiDependency(AreaService)),
        ip_settings: IpSettings = Depends(DiDependency(IpSettings)),
        security: SecurityContext = Depends(DiDependency(SecurityContext)),
    ) -> Result[AppAddressRespVO | None]:
        """查询当前登录会员的默认收件地址，尚未设置时返回 data=None。"""
        user_id = int(security.require().account_id)
        address = await address_service.get_default_user_address(user_id)
        if address is None:
            return Result.success(data=None)
        area_name = area_service.format_area_path(address.area_id) if ip_settings.enabled else None
        return Result.success(data=MemberAddressConvert.to_app_resp(address, area_name))

    @staticmethod
    @app_member_address_controller.get("/list", summary="获得收件地址列表")
    @RoutePolicy(domain="member", realm=SecurityRealm.ACCOUNT)
    async def get_address_list(
        address_service: MemberAddressService = Depends(DiDependency(MemberAddressService)),
        area_service: AreaService = Depends(DiDependency(AreaService)),
        ip_settings: IpSettings = Depends(DiDependency(IpSettings)),
        security: SecurityContext = Depends(DiDependency(SecurityContext)),
    ) -> Result[list[AppAddressRespVO]]:
        """查询当前登录会员的全部收件地址列表。"""
        user_id = int(security.require().account_id)
        addresses = await address_service.get_address_list(user_id)
        area_name_map = (
            {
                area_id: area_service.format_area_path(area_id)
                for area_id in {item.area_id for item in addresses}
            }
            if ip_settings.enabled
            else {}
        )
        return Result.success(data=MemberAddressConvert.to_app_resp_list(addresses, area_name_map))
