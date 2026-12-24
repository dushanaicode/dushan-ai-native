from fastapi import APIRouter, Depends

from framework.starter_di.public import DiDependency
from framework.starter_security.public import SecurityRealm
from framework.starter_web.public import Result, RoutePolicy
from module_member.controller.admin.config.vo.member_config_resp_vo import MemberConfigRespVO
from module_member.controller.admin.config.vo.member_config_save_req_vo import (
    MemberConfigUpdateReqVO,
)
from module_member.service.config.member_config_service import MemberConfigService

member_config_controller = APIRouter(prefix="/config", tags=["管理后台 - 会员设置"])


class MemberConfigController:
    """管理后台 - 会员配置控制器。"""

    @staticmethod
    @member_config_controller.put("/save", summary="保存会员配置")
    @RoutePolicy(permissions=("member:config:save",), realm=SecurityRealm.ACCOUNT)
    async def save_config(
        save_req_vo: MemberConfigUpdateReqVO,
        config_service: MemberConfigService = Depends(DiDependency(MemberConfigService)),
    ) -> Result[bool]:
        """幂等保存会员配置。"""
        await config_service.save_config(save_req_vo, original=save_req_vo.original)
        return Result.success(data=True)

    @staticmethod
    @member_config_controller.get("/get", summary="获得会员配置")
    @RoutePolicy(permissions=("member:config:query",), realm=SecurityRealm.ACCOUNT)
    async def get_config(
        config_service: MemberConfigService = Depends(DiDependency(MemberConfigService)),
    ) -> Result[MemberConfigRespVO]:
        """获取会员配置；未配置时返回默认零值对象。"""
        config = await config_service.get_config()
        if config is None:
            return Result.success(data=MemberConfigRespVO())
        return Result.success(data=MemberConfigRespVO.model_validate(config))
