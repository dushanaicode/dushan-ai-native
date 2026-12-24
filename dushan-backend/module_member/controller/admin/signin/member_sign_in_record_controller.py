from fastapi import APIRouter, Depends, Query

from framework.common.page import PageResult
from framework.starter_di.public import DiDependency
from framework.starter_security.public import SecurityRealm
from framework.starter_web.public import Result, RoutePolicy
from module_member.controller.admin.signin.vo.record.member_sign_in_record_page_req_vo import (
    MemberSignInRecordPageReqVO,
)
from module_member.controller.admin.signin.vo.record.member_sign_in_record_resp_vo import (
    MemberSignInRecordRespVO,
)
from module_member.convert.signin.member_sign_in_record_convert import MemberSignInRecordConvert
from module_member.service.signin.member_sign_in_record_service import MemberSignInRecordService

member_sign_in_record_controller = APIRouter(prefix="/sign-in/record", tags=["管理后台 - 签到记录"])


class MemberSignInRecordController:
    """管理后台 - 签到记录只读控制器。"""

    @staticmethod
    @member_sign_in_record_controller.get("/page", summary="获得签到记录分页")
    @RoutePolicy(
        permissions=("member:sign-in-record:query",),
        realm=SecurityRealm.ACCOUNT,
    )
    async def get_sign_in_record_page(
        page_req_vo: MemberSignInRecordPageReqVO = Query(),
        sign_in_record_service: MemberSignInRecordService = Depends(
            DiDependency(MemberSignInRecordService)
        ),
    ) -> Result[PageResult[MemberSignInRecordRespVO]]:
        """分页查询会员签到记录并批量拼装会员昵称。"""
        page_result = await sign_in_record_service.get_sign_in_record_page(page_req_vo)
        if not page_result.items:
            return Result.success(data=PageResult.empty(total=page_result.total))
        user_ids = {item.user_id for item in page_result.items}
        nickname_map = await sign_in_record_service.get_user_nickname_map(user_ids)
        return Result.success(
            data=MemberSignInRecordConvert.convert_page(page_result, nickname_map)
        )
