from fastapi import APIRouter, Depends

from framework.common.utils import ConversionUtils
from framework.starter_di.public import DiDependency
from framework.starter_web.public import AccessLogPolicy, Result, RoutePolicy
from module_member.controller.app.level.vo.level.app_member_level_resp_vo import (
    AppMemberLevelRespVO,
)
from module_member.service.level.member_level_service import MemberLevelService
from module_system.definitions.constants.public_context_constants import PublicContextConstants

app_member_level_controller = APIRouter(prefix="/level", tags=["用户 App - 会员等级"])


class AppMemberLevelController:
    """用户 App 端会员等级展示控制器。"""

    @staticmethod
    @app_member_level_controller.get("/list", summary="获得会员等级列表")
    @RoutePolicy.public(context=PublicContextConstants.MEMBER_AUTHENTICATION)
    @AccessLogPolicy(enabled=False)
    async def get_level_list(
        level_service: MemberLevelService = Depends(DiDependency(MemberLevelService)),
    ) -> Result[list[AppMemberLevelRespVO]]:
        """返回启用状态的会员等级列表（按等级序号升序）。"""
        levels = await level_service.get_enable_level_list()
        return Result.success(data=ConversionUtils.list_to_vo_list(levels, AppMemberLevelRespVO))
