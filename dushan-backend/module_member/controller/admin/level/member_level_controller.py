from fastapi import APIRouter, Depends, Query

from framework.common.contracts import SnowflakeIdStr
from framework.common.exception import ServiceException
from framework.common.schemas.request import IdReqVO, UpdateStatusReqVO
from framework.common.utils import ConversionUtils
from framework.starter_di.public import DiDependency
from framework.starter_security.public import SecurityRealm
from framework.starter_web.public import AccessLogPolicy, Result, RoutePolicy
from module_member.controller.admin.level.vo.level.member_level_list_req_vo import (
    MemberLevelListReqVO,
)
from module_member.controller.admin.level.vo.level.member_level_resp_vo import MemberLevelRespVO
from module_member.controller.admin.level.vo.level.member_level_save_req_vo import (
    MemberLevelSaveReqVO,
)
from module_member.controller.admin.level.vo.level.member_level_simple_resp_vo import (
    MemberLevelSimpleRespVO,
)
from module_member.definitions.constants.error_code_constants import ErrorCodeConstants
from module_member.service.level.member_level_service import MemberLevelService

member_level_controller = APIRouter(prefix="/level", tags=["管理后台 - 会员等级"])


class MemberLevelController:
    """管理后台 - 会员等级控制器。"""

    @staticmethod
    @member_level_controller.post("/create", summary="创建会员等级")
    @RoutePolicy(permissions=("member:level:create",), realm=SecurityRealm.ACCOUNT)
    async def create_level(
        create_req_vo: MemberLevelSaveReqVO,
        level_service: MemberLevelService = Depends(DiDependency(MemberLevelService)),
    ) -> Result[SnowflakeIdStr]:
        """创建会员等级并返回等级编号。"""
        level_id = await level_service.create_level(create_req_vo)
        return Result.success(data=level_id)

    @staticmethod
    @member_level_controller.put("/update", summary="更新会员等级")
    @RoutePolicy(permissions=("member:level:update",), realm=SecurityRealm.ACCOUNT)
    async def update_level(
        update_req_vo: MemberLevelSaveReqVO,
        level_service: MemberLevelService = Depends(DiDependency(MemberLevelService)),
    ) -> Result[bool]:
        """更新指定会员等级信息。"""
        await level_service.update_level(update_req_vo)
        return Result.success(data=True)

    @staticmethod
    @member_level_controller.put("/update-status", summary="更新会员等级状态")
    @RoutePolicy(permissions=("member:level:update",), realm=SecurityRealm.ACCOUNT)
    async def update_level_status(
        req_vo: UpdateStatusReqVO,
        level_service: MemberLevelService = Depends(DiDependency(MemberLevelService)),
    ) -> Result[bool]:
        """仅更新会员等级启用状态。"""
        await level_service.update_level_status(req_vo.id, req_vo.status)
        return Result.success(data=True)

    @staticmethod
    @member_level_controller.delete("/delete", summary="删除会员等级")
    @RoutePolicy(permissions=("member:level:delete",), realm=SecurityRealm.ACCOUNT)
    async def delete_level(
        req_vo: IdReqVO = Query(),
        level_service: MemberLevelService = Depends(DiDependency(MemberLevelService)),
    ) -> Result[bool]:
        """删除会员等级，存在归属会员时拒绝删除。"""
        await level_service.delete_level(req_vo.id)
        return Result.success(data=True)

    @staticmethod
    @member_level_controller.get("/get", summary="获得会员等级")
    @RoutePolicy(permissions=("member:level:query",), realm=SecurityRealm.ACCOUNT)
    async def get_level(
        req_vo: IdReqVO = Query(),
        level_service: MemberLevelService = Depends(DiDependency(MemberLevelService)),
    ) -> Result[MemberLevelRespVO]:
        """按编号查询会员等级详情，不存在时抛 LEVEL_NOT_EXISTS。"""
        level = await level_service.get_level(req_vo.id)
        if level is None:
            raise ServiceException(ErrorCodeConstants.LEVEL_NOT_EXISTS)
        return Result.success(data=MemberLevelRespVO.model_validate(level))

    @staticmethod
    @member_level_controller.get(
        "/simple-list",
        summary="获取会员等级精简列表",
        description="只返回启用状态的会员等级，用于后台下拉选择",
    )
    @RoutePolicy(
        permissions=("member:level:query", "member:user:query"),
        permission_mode="any",
        realm=SecurityRealm.ACCOUNT,
    )
    @AccessLogPolicy(enabled=False)
    async def get_simple_level_list(
        level_service: MemberLevelService = Depends(DiDependency(MemberLevelService)),
    ) -> Result[list[MemberLevelSimpleRespVO]]:
        """返回启用状态的会员等级精简列表。"""
        levels = await level_service.get_enable_level_list()
        return Result.success(data=ConversionUtils.list_to_vo_list(levels, MemberLevelSimpleRespVO))

    @staticmethod
    @member_level_controller.get("/list", summary="获得会员等级列表")
    @RoutePolicy(permissions=("member:level:query",), realm=SecurityRealm.ACCOUNT)
    async def get_level_list(
        req_vo: MemberLevelListReqVO = Query(),
        level_service: MemberLevelService = Depends(DiDependency(MemberLevelService)),
    ) -> Result[list[MemberLevelRespVO]]:
        """按名称和状态筛选会员等级全量列表。"""
        levels = await level_service.get_level_list_by_vo(req_vo)
        return Result.success(data=ConversionUtils.list_to_vo_list(levels, MemberLevelRespVO))
