from fastapi import APIRouter, Depends, Query

from framework.common.page import PageResult
from framework.starter_di.public import DiDependency
from framework.starter_security.public import SecurityRealm
from framework.starter_web.public import Result, RoutePolicy
from module_member.controller.admin.point.vo.member_point_record_page_req_vo import (
    MemberPointRecordPageReqVO,
)
from module_member.controller.admin.point.vo.member_point_record_resp_vo import (
    MemberPointRecordRespVO,
)
from module_member.convert.point.member_point_record_convert import MemberPointRecordConvert
from module_member.service.point.member_point_record_service import MemberPointRecordService

member_point_record_controller = APIRouter(prefix="/point/record", tags=["管理后台 - 会员积分记录"])


class MemberPointRecordController:
    """管理后台 - 会员积分记录只读控制器。"""

    @staticmethod
    @member_point_record_controller.get("/page", summary="获得会员积分记录分页")
    @RoutePolicy(
        permissions=("member:point-record:query",),
        realm=SecurityRealm.ACCOUNT,
    )
    async def get_point_record_page(
        page_req_vo: MemberPointRecordPageReqVO = Query(),
        point_record_service: MemberPointRecordService = Depends(
            DiDependency(MemberPointRecordService)
        ),
    ) -> Result[PageResult[MemberPointRecordRespVO]]:
        """分页查询会员积分记录并批量拼装会员昵称。"""
        page_result = await point_record_service.get_point_record_page(page_req_vo)
        if not page_result.items:
            return Result.success(data=PageResult.empty(total=page_result.total))
        user_ids = {item.user_id for item in page_result.items}
        nickname_map = await point_record_service.get_user_nickname_map(user_ids)
        return Result.success(data=MemberPointRecordConvert.convert_page(page_result, nickname_map))
