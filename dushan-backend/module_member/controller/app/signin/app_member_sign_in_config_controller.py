from fastapi import APIRouter, Depends

from framework.common.enums import StatusEnum
from framework.common.utils import ConversionUtils
from framework.starter_di.public import DiDependency
from framework.starter_web.public import AccessLogPolicy, Result, RoutePolicy
from module_member.controller.app.signin.vo.config.app_member_sign_in_config_resp_vo import (
    AppMemberSignInConfigRespVO,
)
from module_member.service.signin.member_sign_in_config_service import MemberSignInConfigService
from module_system.definitions.constants.public_context_constants import PublicContextConstants

app_member_sign_in_config_controller = APIRouter(
    prefix="/sign-in/config", tags=["用户 App - 签到规则"]
)


class AppMemberSignInConfigController:
    """用户 App 端签到规则展示控制器。"""

    @staticmethod
    @app_member_sign_in_config_controller.get("/list", summary="获得签到规则列表")
    @RoutePolicy.public(context=PublicContextConstants.MEMBER_AUTHENTICATION)
    @AccessLogPolicy(enabled=False)
    async def get_sign_in_config_list(
        sign_in_config_service: MemberSignInConfigService = Depends(
            DiDependency(MemberSignInConfigService)
        ),
    ) -> Result[list[AppMemberSignInConfigRespVO]]:
        """返回启用状态的签到规则列表（按签到天数升序）。"""
        configs = await sign_in_config_service.get_sign_in_config_list(StatusEnum.ENABLE.code)
        return Result.success(
            data=ConversionUtils.list_to_vo_list(configs, AppMemberSignInConfigRespVO)
        )
