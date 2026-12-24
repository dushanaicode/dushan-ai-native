from fastapi import APIRouter, Depends, Query

from framework.common.page import PageQuery, PageResult
from framework.starter_di.public import DiDependency
from framework.starter_security.public import SecurityContext, SecurityRealm
from framework.starter_web.public import Result, RoutePolicy
from module_member.controller.app.signin.vo.record.app_member_sign_in_record_resp_vo import (
    AppMemberSignInRecordRespVO,
)
from module_member.controller.app.signin.vo.record.app_member_sign_in_record_summary_resp_vo import (
    AppMemberSignInRecordSummaryRespVO,
)
from module_member.service.signin.member_sign_in_record_service import MemberSignInRecordService

app_member_sign_in_record_controller = APIRouter(
    prefix="/sign-in/record", tags=["用户 App - 签到记录"]
)


class AppMemberSignInRecordController:
    """用户 App 端签到与签到记录控制器。"""

    @staticmethod
    @app_member_sign_in_record_controller.get("/get-summary", summary="获得个人签到统计")
    @RoutePolicy(domain="member", realm=SecurityRealm.ACCOUNT)
    async def get_sign_in_record_summary(
        sign_in_record_service: MemberSignInRecordService = Depends(
            DiDependency(MemberSignInRecordService)
        ),
        security: SecurityContext = Depends(DiDependency(SecurityContext)),
    ) -> Result[AppMemberSignInRecordSummaryRespVO]:
        """返回当前登录会员的累计签到天数、连续天数与今日是否已签。"""
        user_id = int(security.require().account_id)
        summary = await sign_in_record_service.get_sign_in_record_summary(user_id)
        return Result.success(data=summary)

    @staticmethod
    @app_member_sign_in_record_controller.post("/create", summary="签到")
    @RoutePolicy(domain="member", realm=SecurityRealm.ACCOUNT)
    async def create_sign_in_record(
        sign_in_record_service: MemberSignInRecordService = Depends(
            DiDependency(MemberSignInRecordService)
        ),
        security: SecurityContext = Depends(DiDependency(SecurityContext)),
    ) -> Result[AppMemberSignInRecordRespVO]:
        """执行当前登录会员今日签到并返回奖励明细。"""
        user_id = int(security.require().account_id)
        record = await sign_in_record_service.create_sign_record(user_id)
        return Result.success(data=AppMemberSignInRecordRespVO.model_validate(record))

    @staticmethod
    @app_member_sign_in_record_controller.get("/page", summary="获得本人签到记录分页")
    @RoutePolicy(domain="member", realm=SecurityRealm.ACCOUNT)
    async def get_sign_in_record_page(
        page_req_vo: PageQuery = Query(),
        sign_in_record_service: MemberSignInRecordService = Depends(
            DiDependency(MemberSignInRecordService)
        ),
        security: SecurityContext = Depends(DiDependency(SecurityContext)),
    ) -> Result[PageResult[AppMemberSignInRecordRespVO]]:
        """仅查询当前登录会员本人的签到记录分页。"""
        user_id = int(security.require().account_id)
        page_result = await sign_in_record_service.get_user_sign_record_page(user_id, page_req_vo)
        return Result.success(data=page_result.convert(AppMemberSignInRecordRespVO))
