from fastapi import APIRouter, Depends, Request

from framework.common.enums import StatusEnum, UserTypeEnum
from framework.common.exception import ServiceException
from framework.starter_di.public import DiDependency
from framework.starter_protection.public import RateLimitRule, rate_limit
from framework.starter_security.public import SecurityContext, SecurityRealm
from framework.starter_web.public import AccessLogPolicy, Result, RoutePolicy
from module_member.controller.app.user.vo.app_member_online_device_req_vo import (
    AppMemberOnlineDeviceReqVO,
)
from module_member.controller.app.user.vo.app_member_online_device_resp_vo import (
    AppMemberOnlineDeviceRespVO,
)
from module_member.controller.app.user.vo.app_member_user_delete_req_vo import (
    AppMemberUserDeleteReqVO,
)
from module_member.controller.app.user.vo.app_member_user_info_resp_vo import (
    AppMemberUserInfoRespVO,
)
from module_member.controller.app.user.vo.app_member_user_level_resp_vo import (
    AppMemberUserLevelRespVO,
)
from module_member.controller.app.user.vo.app_member_user_reset_password_req_vo import (
    AppMemberUserResetPasswordReqVO,
)
from module_member.controller.app.user.vo.app_member_user_update_mobile_req_vo import (
    AppMemberUserUpdateMobileReqVO,
)
from module_member.controller.app.user.vo.app_member_user_update_password_req_vo import (
    AppMemberUserUpdatePasswordReqVO,
)
from module_member.controller.app.user.vo.app_member_user_update_req_vo import (
    AppMemberUserUpdateReqVO,
)
from module_member.convert.user.member_user_convert import MemberUserConvert
from module_member.definitions.constants.error_code_constants import ErrorCodeConstants
from module_member.service.level.member_level_service import MemberLevelService
from module_member.service.user.member_user_service import MemberUserService
from module_system.api.oauth2.oauth2_device_api import OAuth2DeviceApi
from module_system.definitions.constants.public_context_constants import PublicContextConstants

app_member_user_controller = APIRouter(prefix="/user", tags=["用户 App - 会员个人中心"])


class AppMemberUserController:
    """用户 App 端会员个人中心控制器。"""

    @staticmethod
    @app_member_user_controller.get("/get", summary="获得当前会员基本信息")
    @RoutePolicy(domain="member", realm=SecurityRealm.ACCOUNT)
    async def get_user_info(
        user_service: MemberUserService = Depends(DiDependency(MemberUserService)),
        level_service: MemberLevelService = Depends(DiDependency(MemberLevelService)),
        security: SecurityContext = Depends(DiDependency(SecurityContext)),
    ) -> Result[AppMemberUserInfoRespVO]:
        """查询当前已登录会员的基本信息并回填启用状态的等级概要。"""
        user_id = int(security.require().account_id)
        user = await user_service.get_user(user_id)
        if user is None:
            raise ServiceException(ErrorCodeConstants.USER_NOT_EXISTS)
        level_vo: AppMemberUserLevelRespVO | None = None
        if user.level_id is not None:
            level = await level_service.get_level(user.level_id)
            if level is not None and level.status == StatusEnum.ENABLE.code:
                level_vo = AppMemberUserLevelRespVO(
                    id=level.id,
                    name=level.name,
                    level=level.level,
                    icon=level.icon,
                )
        return Result.success(data=MemberUserConvert.to_app_user_info(user, level=level_vo))

    @staticmethod
    @app_member_user_controller.put("/update", summary="修改当前会员基本信息")
    @RoutePolicy(domain="member", realm=SecurityRealm.ACCOUNT)
    async def update_user(
        req_vo: AppMemberUserUpdateReqVO,
        user_service: MemberUserService = Depends(DiDependency(MemberUserService)),
        security: SecurityContext = Depends(DiDependency(SecurityContext)),
    ) -> Result[bool]:
        """按白名单字段修改当前会员昵称、头像与性别。"""
        await user_service.update_user_by_app(int(security.require().account_id), req_vo)
        return Result.success(data=True)

    @staticmethod
    @app_member_user_controller.put("/update-mobile", summary="修改当前会员手机")
    @RoutePolicy(domain="member", realm=SecurityRealm.ACCOUNT)
    async def update_user_mobile(
        req_vo: AppMemberUserUpdateMobileReqVO,
        user_service: MemberUserService = Depends(DiDependency(MemberUserService)),
        security: SecurityContext = Depends(DiDependency(SecurityContext)),
    ) -> Result[bool]:
        """校验短信验证码后修改当前会员手机号码并同步身份凭证。"""
        await user_service.update_user_mobile(int(security.require().account_id), req_vo)
        return Result.success(data=True)

    @staticmethod
    @app_member_user_controller.put("/update-password", summary="修改当前会员密码")
    @RoutePolicy(domain="member", realm=SecurityRealm.ACCOUNT)
    @AccessLogPolicy(enabled=False)
    async def update_user_password(
        req_vo: AppMemberUserUpdatePasswordReqVO,
        user_service: MemberUserService = Depends(DiDependency(MemberUserService)),
        security: SecurityContext = Depends(DiDependency(SecurityContext)),
    ) -> Result[bool]:
        """校验短信验证码后修改当前会员密码并吊销该会员全部有效令牌。"""
        await user_service.update_user_password(int(security.require().account_id), req_vo)
        return Result.success(data=True)

    @staticmethod
    @app_member_user_controller.post("/request-deletion", summary="申请注销当前会员账号")
    @RoutePolicy(domain="member", realm=SecurityRealm.ACCOUNT)
    @AccessLogPolicy(enabled=False)
    async def request_deletion(
        req_vo: AppMemberUserDeleteReqVO,
        user_service: MemberUserService = Depends(DiDependency(MemberUserService)),
        security: SecurityContext = Depends(DiDependency(SecurityContext)),
    ) -> Result[bool]:
        """首次申请或已在冷静期均返回已申请。"""
        await user_service.request_deletion(int(security.require().account_id), req_vo.code)
        return Result.success(data=True)

    @staticmethod
    @app_member_user_controller.put("/reset-password", summary="重置会员密码")
    @RoutePolicy.public(context=PublicContextConstants.MEMBER_AUTHENTICATION)
    @AccessLogPolicy(enabled=False)
    @rate_limit(
        "member.user.reset_password",
        rules=(RateLimitRule(algorithm="fixed", capacity=5, window_ms=60000),),
    )
    async def reset_user_password(
        request: Request,
        req_vo: AppMemberUserResetPasswordReqVO,
        user_service: MemberUserService = Depends(DiDependency(MemberUserService)),
    ) -> Result[bool]:
        """校验手机短信验证码后重置会员密码并吊销该会员全部有效令牌。"""
        await user_service.reset_user_password(req_vo)
        return Result.success(data=True)

    @staticmethod
    @app_member_user_controller.get("/online-devices", summary="获取当前会员在线设备列表")
    @RoutePolicy(domain="member", realm=SecurityRealm.ACCOUNT)
    async def get_user_online_devices(
        device_api: OAuth2DeviceApi = Depends(DiDependency(OAuth2DeviceApi)),
        security: SecurityContext = Depends(DiDependency(SecurityContext)),
    ) -> Result[list[AppMemberOnlineDeviceRespVO]]:
        """按设备聚合查询当前已登录会员的在线设备列表。"""
        devices = await device_api.get_user_online_devices(
            security.require(),
            UserTypeEnum.MEMBER,
        )
        return Result.success(
            data=[AppMemberOnlineDeviceRespVO.model_validate(item) for item in devices]
        )

    @staticmethod
    @app_member_user_controller.delete("/online-devices/others", summary="退出其他所有设备")
    @RoutePolicy(domain="member", realm=SecurityRealm.ACCOUNT)
    async def kickout_other_devices(
        device_api: OAuth2DeviceApi = Depends(DiDependency(OAuth2DeviceApi)),
        security: SecurityContext = Depends(DiDependency(SecurityContext)),
    ) -> Result[bool]:
        """仅保留当前会员的本次登录。"""
        await device_api.kickout_other_devices(security.require(), UserTypeEnum.MEMBER)
        return Result.success(data=True)

    @staticmethod
    @app_member_user_controller.delete("/online-devices/{tokenId}", summary="下线当前会员指定设备")
    @RoutePolicy(domain="member", realm=SecurityRealm.ACCOUNT)
    async def kickout_online_device(
        req_vo: AppMemberOnlineDeviceReqVO = Depends(AppMemberOnlineDeviceReqVO.from_path),
        device_api: OAuth2DeviceApi = Depends(DiDependency(OAuth2DeviceApi)),
        security: SecurityContext = Depends(DiDependency(SecurityContext)),
    ) -> Result[bool]:
        """校验设备归属当前会员并撤销该设备全部在线会话。"""
        current_user_id = int(security.require().account_id)
        await device_api.kickout_online_device(
            req_vo.token_id,
            current_user_id,
            UserTypeEnum.MEMBER,
        )
        return Result.success(data=True)
