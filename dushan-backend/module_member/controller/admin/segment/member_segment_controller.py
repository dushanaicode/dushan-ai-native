from fastapi import APIRouter, Depends, Query

from framework.common.contracts import SnowflakeIdStr
from framework.common.exception import ServiceException
from framework.common.page import PageResult
from framework.common.schemas.request import IdReqVO, UpdateStatusReqVO
from framework.starter_di.public import DiDependency
from framework.starter_security.public import SecurityRealm
from framework.starter_web.public import AccessLogPolicy, Result, RoutePolicy
from module_member.controller.admin.segment.vo.member_segment_page_req_vo import (
    MemberSegmentPageReqVO,
)
from module_member.controller.admin.segment.vo.member_segment_resp_vo import MemberSegmentRespVO
from module_member.controller.admin.segment.vo.member_segment_save_req_vo import (
    MemberSegmentSaveReqVO,
)
from module_member.controller.admin.segment.vo.member_segment_user_page_req_vo import (
    MemberSegmentUserPageReqVO,
)
from module_member.controller.admin.user.vo.member_user_simple_resp_vo import MemberUserSimpleRespVO
from module_member.definitions.constants.error_code_constants import ErrorCodeConstants
from module_member.service.segment.member_segment_service import MemberSegmentService
from module_member.service.user.member_user_service import MemberUserService

member_segment_controller = APIRouter(prefix="/segment", tags=["Member - 会员动态分群"])


class MemberSegmentController:
    @staticmethod
    @member_segment_controller.post("/create", summary="创建会员分群")
    @RoutePolicy(
        permissions=("member:segment:create",),
        realm=SecurityRealm.ACCOUNT,
    )
    async def create_segment(
        create_req_vo: MemberSegmentSaveReqVO,
        segment_service: MemberSegmentService = Depends(DiDependency(MemberSegmentService)),
    ) -> Result[SnowflakeIdStr]:
        segment_id = await segment_service.create_segment(create_req_vo)
        return Result.success(data=segment_id)

    @staticmethod
    @member_segment_controller.put("/update", summary="更新会员分群")
    @RoutePolicy(
        permissions=("member:segment:update",),
        realm=SecurityRealm.ACCOUNT,
    )
    async def update_segment(
        update_req_vo: MemberSegmentSaveReqVO,
        segment_service: MemberSegmentService = Depends(DiDependency(MemberSegmentService)),
    ) -> Result[bool]:
        await segment_service.update_segment(update_req_vo)
        return Result.success(data=True)

    @staticmethod
    @member_segment_controller.put("/update-status", summary="更新会员分群状态")
    @RoutePolicy(
        permissions=("member:segment:update",),
        realm=SecurityRealm.ACCOUNT,
    )
    async def update_segment_status(
        req_vo: UpdateStatusReqVO,
        segment_service: MemberSegmentService = Depends(DiDependency(MemberSegmentService)),
    ) -> Result[bool]:
        await segment_service.update_segment_status(req_vo.id, req_vo.status)
        return Result.success(data=True)

    @staticmethod
    @member_segment_controller.delete("/delete", summary="删除会员分群")
    @RoutePolicy(
        permissions=("member:segment:delete",),
        realm=SecurityRealm.ACCOUNT,
    )
    async def delete_segment(
        req_vo: IdReqVO = Query(),
        segment_service: MemberSegmentService = Depends(DiDependency(MemberSegmentService)),
    ) -> Result[bool]:
        await segment_service.delete_segment(req_vo.id)
        return Result.success(data=True)

    @staticmethod
    @member_segment_controller.get("/get", summary="获得会员分群详情")
    @RoutePolicy(
        permissions=("member:segment:query",),
        realm=SecurityRealm.ACCOUNT,
    )
    async def get_segment(
        req_vo: IdReqVO = Query(),
        segment_service: MemberSegmentService = Depends(DiDependency(MemberSegmentService)),
    ) -> Result[MemberSegmentRespVO]:
        segment = await segment_service.get_segment(req_vo.id)
        if segment is None:
            raise ServiceException(ErrorCodeConstants.SEGMENT_NOT_EXISTS)
        return Result.success(data=MemberSegmentRespVO.model_validate(segment))

    @staticmethod
    @member_segment_controller.get("/page", summary="获得会员分群分页列表")
    @RoutePolicy(
        permissions=("member:segment:query",),
        realm=SecurityRealm.ACCOUNT,
    )
    async def get_segment_page(
        page_req_vo: MemberSegmentPageReqVO = Query(),
        segment_service: MemberSegmentService = Depends(DiDependency(MemberSegmentService)),
    ) -> Result[PageResult[MemberSegmentRespVO]]:
        page_result = await segment_service.get_segment_page(page_req_vo)
        return Result.success(data=page_result.convert(MemberSegmentRespVO))

    @staticmethod
    @member_segment_controller.get("/get-user-ids", summary="分页获得分群命中的会员编号列表")
    @RoutePolicy(
        permissions=("member:segment:query",),
        realm=SecurityRealm.ACCOUNT,
    )
    async def get_segment_user_ids(
        page_req_vo: MemberSegmentUserPageReqVO = Query(),
        segment_service: MemberSegmentService = Depends(DiDependency(MemberSegmentService)),
    ) -> Result[PageResult[SnowflakeIdStr]]:
        page_result = await segment_service.get_segment_user_id_page(page_req_vo)
        return Result.success(
            data=PageResult[SnowflakeIdStr](items=page_result.items, total=page_result.total)
        )

    @staticmethod
    @member_segment_controller.get("/user-page", summary="分页获得分群命中的会员精简信息")
    @RoutePolicy(
        permissions=("member:segment:query", "member:user:query"),
        realm=SecurityRealm.ACCOUNT,
    )
    @AccessLogPolicy(enabled=False)
    async def get_segment_user_page(
        page_req_vo: MemberSegmentUserPageReqVO = Query(),
        segment_service: MemberSegmentService = Depends(DiDependency(MemberSegmentService)),
        user_service: MemberUserService = Depends(DiDependency(MemberUserService)),
    ) -> Result[PageResult[MemberUserSimpleRespVO]]:
        page = await segment_service.get_segment_user_id_page(page_req_vo)
        users = {user.id: user for user in await user_service.get_user_list(page.items)}
        if len(users) != len(page.items):
            raise ServiceException(ErrorCodeConstants.USER_NOT_EXISTS)
        return Result.success(
            data=PageResult[MemberUserSimpleRespVO](
                items=[MemberUserSimpleRespVO.model_validate(users[uid]) for uid in page.items],
                total=page.total,
            )
        )

    @staticmethod
    @member_segment_controller.post("/clear-cache", summary="清除并重算单个分群缓存")
    @RoutePolicy(
        permissions=("member:segment:update",),
        realm=SecurityRealm.ACCOUNT,
    )
    async def clear_segment_cache(
        req_vo: IdReqVO,
        segment_service: MemberSegmentService = Depends(DiDependency(MemberSegmentService)),
    ) -> Result[bool]:
        await segment_service.clear_segment_cache(req_vo.id)
        return Result.success(data=True)
