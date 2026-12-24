from fastapi import APIRouter, Depends, Query

from framework.common.page import PageResult
from framework.starter_di.public import DiDependency
from framework.starter_security.public import SecurityContext, SecurityRealm
from framework.starter_web.public import Result, RoutePolicy
from module_member.controller.app.point.vo.app_member_point_record_page_req_vo import (
    AppMemberPointRecordPageReqVO,
)
from module_member.controller.app.point.vo.app_member_point_record_resp_vo import (
    AppMemberPointRecordRespVO,
)
from module_member.service.point.member_point_record_service import MemberPointRecordService

app_member_point_record_controller = APIRouter(
    prefix="/point/record", tags=["用户 App - 会员积分记录"]
)


class AppMemberPointRecordController:
    """用户 App 端会员积分记录控制器。"""

    @staticmethod
    @app_member_point_record_controller.get("/page", summary="获得本人会员积分记录分页")
    @RoutePolicy(domain="member", realm=SecurityRealm.ACCOUNT)
    async def get_point_record_page(
        page_req_vo: AppMemberPointRecordPageReqVO = Query(),
        point_record_service: MemberPointRecordService = Depends(
            DiDependency(MemberPointRecordService)
        ),
        security: SecurityContext = Depends(DiDependency(SecurityContext)),
    ) -> Result[PageResult[AppMemberPointRecordRespVO]]:
        """仅查询当前登录会员本人的积分流水，拒绝查询其他会员记录。"""
        user_id = int(security.require().account_id)
        page_result = await point_record_service.get_user_point_record_page(user_id, page_req_vo)
        return Result.success(data=page_result.convert(AppMemberPointRecordRespVO))
