from fastapi import APIRouter, Depends, Query

from framework.common.contracts import SnowflakeIdStr
from framework.common.exception import ServiceException
from framework.common.schemas.request import IdReqVO, UpdateStatusReqVO
from framework.common.utils import ConversionUtils
from framework.starter_di.public import DiDependency
from framework.starter_security.public import SecurityRealm
from framework.starter_web.public import Result, RoutePolicy
from module_member.controller.admin.signin.vo.config.member_sign_in_config_resp_vo import (
    MemberSignInConfigRespVO,
)
from module_member.controller.admin.signin.vo.config.member_sign_in_config_save_req_vo import (
    MemberSignInConfigSaveReqVO,
)
from module_member.definitions.constants.error_code_constants import ErrorCodeConstants
from module_member.service.signin.member_sign_in_config_service import MemberSignInConfigService

member_sign_in_config_controller = APIRouter(prefix="/sign-in/config", tags=["管理后台 - 签到规则"])


class MemberSignInConfigController:
    """管理后台 - 签到规则控制器。"""

    @staticmethod
    @member_sign_in_config_controller.post("/create", summary="创建签到规则")
    @RoutePolicy(
        permissions=("member:sign-in-config:create",),
        realm=SecurityRealm.ACCOUNT,
    )
    async def create_sign_in_config(
        create_req_vo: MemberSignInConfigSaveReqVO,
        sign_in_config_service: MemberSignInConfigService = Depends(
            DiDependency(MemberSignInConfigService)
        ),
    ) -> Result[SnowflakeIdStr]:
        """创建签到天数规则并返回规则编号。"""
        config_id = await sign_in_config_service.create_sign_in_config(create_req_vo)
        return Result.success(data=config_id)

    @staticmethod
    @member_sign_in_config_controller.put("/update", summary="更新签到规则")
    @RoutePolicy(
        permissions=("member:sign-in-config:update",),
        realm=SecurityRealm.ACCOUNT,
    )
    async def update_sign_in_config(
        update_req_vo: MemberSignInConfigSaveReqVO,
        sign_in_config_service: MemberSignInConfigService = Depends(
            DiDependency(MemberSignInConfigService)
        ),
    ) -> Result[bool]:
        """更新指定签到天数规则。"""
        await sign_in_config_service.update_sign_in_config(update_req_vo)
        return Result.success(data=True)

    @staticmethod
    @member_sign_in_config_controller.put("/update-status", summary="更新签到规则状态")
    @RoutePolicy(
        permissions=("member:sign-in-config:update",),
        realm=SecurityRealm.ACCOUNT,
    )
    async def update_sign_in_config_status(
        req_vo: UpdateStatusReqVO,
        sign_in_config_service: MemberSignInConfigService = Depends(
            DiDependency(MemberSignInConfigService)
        ),
    ) -> Result[bool]:
        """仅更新指定签到天数规则启用状态。"""
        await sign_in_config_service.update_sign_in_config_status(req_vo.id, req_vo.status)
        return Result.success(data=True)

    @staticmethod
    @member_sign_in_config_controller.delete("/delete", summary="删除签到规则")
    @RoutePolicy(
        permissions=("member:sign-in-config:delete",),
        realm=SecurityRealm.ACCOUNT,
    )
    async def delete_sign_in_config(
        req_vo: IdReqVO = Query(),
        sign_in_config_service: MemberSignInConfigService = Depends(
            DiDependency(MemberSignInConfigService)
        ),
    ) -> Result[bool]:
        """删除指定签到天数规则。"""
        await sign_in_config_service.delete_sign_in_config(req_vo.id)
        return Result.success(data=True)

    @staticmethod
    @member_sign_in_config_controller.get("/get", summary="获得签到规则")
    @RoutePolicy(
        permissions=("member:sign-in-config:query",),
        realm=SecurityRealm.ACCOUNT,
    )
    async def get_sign_in_config(
        req_vo: IdReqVO = Query(),
        sign_in_config_service: MemberSignInConfigService = Depends(
            DiDependency(MemberSignInConfigService)
        ),
    ) -> Result[MemberSignInConfigRespVO]:
        """按编号查询签到规则详情，不存在时抛 SIGN_IN_CONFIG_NOT_EXISTS。"""
        config = await sign_in_config_service.get_sign_in_config(req_vo.id)
        if config is None:
            raise ServiceException(ErrorCodeConstants.SIGN_IN_CONFIG_NOT_EXISTS)
        return Result.success(data=MemberSignInConfigRespVO.model_validate(config))

    @staticmethod
    @member_sign_in_config_controller.get("/list", summary="获得签到规则列表")
    @RoutePolicy(
        permissions=("member:sign-in-config:query",),
        realm=SecurityRealm.ACCOUNT,
    )
    async def get_sign_in_config_list(
        sign_in_config_service: MemberSignInConfigService = Depends(
            DiDependency(MemberSignInConfigService)
        ),
    ) -> Result[list[MemberSignInConfigRespVO]]:
        """返回全部签到规则列表（按签到天数升序）。"""
        configs = await sign_in_config_service.get_sign_in_config_list()
        return Result.success(
            data=ConversionUtils.list_to_vo_list(configs, MemberSignInConfigRespVO)
        )
