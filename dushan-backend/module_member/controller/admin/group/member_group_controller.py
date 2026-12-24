from fastapi import APIRouter, Depends, Query

from framework.common.contracts import SnowflakeIdStr
from framework.common.exception import ServiceException
from framework.common.page import PageResult
from framework.common.schemas.request import IdReqVO, UpdateStatusReqVO
from framework.starter_di.public import DiDependency
from framework.starter_security.public import SecurityRealm
from framework.starter_web.public import AccessLogPolicy, Result, RoutePolicy
from module_member.controller.admin.group.vo.member_group_create_req_vo import (
    MemberGroupCreateReqVO,
)
from module_member.controller.admin.group.vo.member_group_page_req_vo import MemberGroupPageReqVO
from module_member.controller.admin.group.vo.member_group_resp_vo import MemberGroupRespVO
from module_member.controller.admin.group.vo.member_group_simple_resp_vo import (
    MemberGroupSimpleRespVO,
)
from module_member.controller.admin.group.vo.member_group_update_req_vo import (
    MemberGroupUpdateReqVO,
)
from module_member.definitions.constants.error_code_constants import ErrorCodeConstants
from module_member.service.group.member_group_service import MemberGroupService

member_group_controller = APIRouter(prefix="/group", tags=["Member - 会员分组"])


class MemberGroupController:
    """管理后台 - 会员分组控制器。"""

    @staticmethod
    @member_group_controller.post("/create", summary="创建会员分组")
    @RoutePolicy(permissions=("member:group:create",), realm=SecurityRealm.ACCOUNT)
    async def create_group(
        create_req_vo: MemberGroupCreateReqVO,
        group_service: MemberGroupService = Depends(DiDependency(MemberGroupService)),
    ) -> Result[SnowflakeIdStr]:
        """创建会员分组并返回雪花编号。"""
        group_id = await group_service.create_group(create_req_vo)
        return Result.success(data=group_id)

    @staticmethod
    @member_group_controller.put("/update", summary="更新会员分组")
    @RoutePolicy(permissions=("member:group:update",), realm=SecurityRealm.ACCOUNT)
    async def update_group(
        update_req_vo: MemberGroupUpdateReqVO,
        group_service: MemberGroupService = Depends(DiDependency(MemberGroupService)),
    ) -> Result[bool]:
        """更新会员分组。"""
        await group_service.update_group(update_req_vo)
        return Result.success(data=True)

    @staticmethod
    @member_group_controller.put("/update-status", summary="更新会员分组状态")
    @RoutePolicy(permissions=("member:group:update",), realm=SecurityRealm.ACCOUNT)
    async def update_group_status(
        req_vo: UpdateStatusReqVO,
        group_service: MemberGroupService = Depends(DiDependency(MemberGroupService)),
    ) -> Result[bool]:
        """仅更新会员分组启用状态。"""
        await group_service.update_group_status(req_vo.id, req_vo.status)
        return Result.success(data=True)

    @staticmethod
    @member_group_controller.delete("/delete", summary="删除会员分组")
    @RoutePolicy(permissions=("member:group:delete",), realm=SecurityRealm.ACCOUNT)
    async def delete_group(
        req_vo: IdReqVO = Query(),
        group_service: MemberGroupService = Depends(DiDependency(MemberGroupService)),
    ) -> Result[bool]:
        """删除会员分组。"""
        await group_service.delete_group(req_vo.id)
        return Result.success(data=True)

    @staticmethod
    @member_group_controller.get("/get", summary="获得会员分组详情")
    @RoutePolicy(permissions=("member:group:query",), realm=SecurityRealm.ACCOUNT)
    async def get_group(
        req_vo: IdReqVO = Query(),
        group_service: MemberGroupService = Depends(DiDependency(MemberGroupService)),
    ) -> Result[MemberGroupRespVO]:
        """获得单个会员分组详情，不存在时抛出 GROUP_NOT_EXISTS。"""
        group = await group_service.get_group(req_vo.id)
        if group is None:
            raise ServiceException(ErrorCodeConstants.GROUP_NOT_EXISTS)
        return Result.success(data=MemberGroupRespVO.model_validate(group))

    @staticmethod
    @member_group_controller.get(
        "/simple-list",
        summary="获取会员分组精简列表",
        description="仅返回已启用的会员分组，用于下拉选择",
    )
    @RoutePolicy(
        permissions=("member:group:query", "member:user:query"),
        permission_mode="any",
        realm=SecurityRealm.ACCOUNT,
    )
    @AccessLogPolicy(enabled=False)
    async def get_simple_group_list(
        group_service: MemberGroupService = Depends(DiDependency(MemberGroupService)),
    ) -> Result[list[MemberGroupSimpleRespVO]]:
        """返回已启用的会员分组精简列表。"""
        groups = await group_service.get_enable_group_list()
        return Result.success(
            data=[MemberGroupSimpleRespVO.model_validate(item) for item in groups]
        )

    @staticmethod
    @member_group_controller.get("/page", summary="获得会员分组分页列表")
    @RoutePolicy(permissions=("member:group:query",), realm=SecurityRealm.ACCOUNT)
    async def get_group_page(
        page_req_vo: MemberGroupPageReqVO = Query(),
        group_service: MemberGroupService = Depends(DiDependency(MemberGroupService)),
    ) -> Result[PageResult[MemberGroupRespVO]]:
        """分页查询会员分组。"""
        page_result = await group_service.get_group_page(page_req_vo)
        return Result.success(data=page_result.convert(MemberGroupRespVO))
