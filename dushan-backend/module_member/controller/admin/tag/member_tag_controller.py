from fastapi import APIRouter, Depends, Query

from framework.common.contracts import SnowflakeIdStr
from framework.common.exception import ServiceException
from framework.common.page import PageResult
from framework.common.schemas.request import IdListReqVO, IdReqVO
from framework.starter_di.public import DiDependency
from framework.starter_security.public import SecurityRealm
from framework.starter_web.public import AccessLogPolicy, Result, RoutePolicy
from module_member.controller.admin.tag.vo.member_tag_create_req_vo import MemberTagCreateReqVO
from module_member.controller.admin.tag.vo.member_tag_page_req_vo import MemberTagPageReqVO
from module_member.controller.admin.tag.vo.member_tag_resp_vo import MemberTagRespVO
from module_member.controller.admin.tag.vo.member_tag_update_req_vo import MemberTagUpdateReqVO
from module_member.controller.admin.tag.vo.member_user_tag_update_req_vo import (
    MemberUserTagUpdateReqVO,
)
from module_member.definitions.constants.error_code_constants import ErrorCodeConstants
from module_member.service.tag.member_tag_service import MemberTagService

member_tag_controller = APIRouter(prefix="/tag", tags=["Member - 会员标签"])


class MemberTagController:
    """管理后台 - 会员标签控制器。"""

    @staticmethod
    @member_tag_controller.post("/create", summary="创建会员标签")
    @RoutePolicy(permissions=("member:tag:create",), realm=SecurityRealm.ACCOUNT)
    async def create_tag(
        create_req_vo: MemberTagCreateReqVO,
        tag_service: MemberTagService = Depends(DiDependency(MemberTagService)),
    ) -> Result[SnowflakeIdStr]:
        """创建会员标签并返回雪花编号。"""
        tag_id = await tag_service.create_tag(create_req_vo)
        return Result.success(data=tag_id)

    @staticmethod
    @member_tag_controller.put("/update", summary="更新会员标签")
    @RoutePolicy(permissions=("member:tag:update",), realm=SecurityRealm.ACCOUNT)
    async def update_tag(
        update_req_vo: MemberTagUpdateReqVO,
        tag_service: MemberTagService = Depends(DiDependency(MemberTagService)),
    ) -> Result[bool]:
        """更新会员标签。"""
        await tag_service.update_tag(update_req_vo)
        return Result.success(data=True)

    @staticmethod
    @member_tag_controller.delete("/delete", summary="删除会员标签")
    @RoutePolicy(permissions=("member:tag:delete",), realm=SecurityRealm.ACCOUNT)
    async def delete_tag(
        req_vo: IdReqVO = Query(),
        tag_service: MemberTagService = Depends(DiDependency(MemberTagService)),
    ) -> Result[bool]:
        """删除会员标签。"""
        await tag_service.delete_tag(req_vo.id)
        return Result.success(data=True)

    @staticmethod
    @member_tag_controller.get("/get", summary="获得会员标签详情")
    @RoutePolicy(permissions=("member:tag:query",), realm=SecurityRealm.ACCOUNT)
    async def get_tag(
        req_vo: IdReqVO = Query(),
        tag_service: MemberTagService = Depends(DiDependency(MemberTagService)),
    ) -> Result[MemberTagRespVO]:
        """获得单个会员标签详情，不存在时抛出 TAG_NOT_EXISTS。"""
        tag = await tag_service.get_tag(req_vo.id)
        if tag is None:
            raise ServiceException(ErrorCodeConstants.TAG_NOT_EXISTS)
        return Result.success(data=MemberTagRespVO.model_validate(tag))

    @staticmethod
    @member_tag_controller.get(
        "/simple-list",
        summary="获取会员标签精简列表",
        description="返回全部会员标签，用于下拉选择",
    )
    @RoutePolicy(
        permissions=("member:tag:query", "member:user:query"),
        permission_mode="any",
        realm=SecurityRealm.ACCOUNT,
    )
    @AccessLogPolicy(enabled=False)
    async def get_simple_tag_list(
        tag_service: MemberTagService = Depends(DiDependency(MemberTagService)),
    ) -> Result[list[MemberTagRespVO]]:
        """返回全部会员标签列表。"""
        tags = await tag_service.get_tag_list()
        return Result.success(data=[MemberTagRespVO.model_validate(item) for item in tags])

    @staticmethod
    @member_tag_controller.get("/list", summary="按编号列表获得会员标签")
    @RoutePolicy(permissions=("member:tag:query",), realm=SecurityRealm.ACCOUNT)
    async def get_tag_list(
        req_vo: IdListReqVO = Query(),
        tag_service: MemberTagService = Depends(DiDependency(MemberTagService)),
    ) -> Result[list[MemberTagRespVO]]:
        """按重复查询参数 ids 批量查询会员标签。"""
        tags = await tag_service.get_tag_list(req_vo.ids)
        return Result.success(data=[MemberTagRespVO.model_validate(item) for item in tags])

    @staticmethod
    @member_tag_controller.get("/page", summary="获得会员标签分页列表")
    @RoutePolicy(permissions=("member:tag:query",), realm=SecurityRealm.ACCOUNT)
    async def get_tag_page(
        page_req_vo: MemberTagPageReqVO = Query(),
        tag_service: MemberTagService = Depends(DiDependency(MemberTagService)),
    ) -> Result[PageResult[MemberTagRespVO]]:
        """分页查询会员标签。"""
        page_result = await tag_service.get_tag_page(page_req_vo)
        return Result.success(data=page_result.convert(MemberTagRespVO))

    @staticmethod
    @member_tag_controller.post("/update-user-tag", summary="批量给会员打标或移出标签")
    @RoutePolicy(permissions=("member:tag:update",), realm=SecurityRealm.ACCOUNT)
    async def update_user_tag(
        req_vo: MemberUserTagUpdateReqVO,
        tag_service: MemberTagService = Depends(DiDependency(MemberTagService)),
    ) -> Result[bool]:
        """批量给指定会员集合添加或移出标签。"""
        await tag_service.update_user_tag(req_vo)
        return Result.success(data=True)
