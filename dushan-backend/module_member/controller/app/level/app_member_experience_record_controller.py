from fastapi import APIRouter, Depends, Query

from framework.common.page import PageQuery, PageResult
from framework.starter_di.public import DiDependency
from framework.starter_security.public import SecurityContext, SecurityRealm
from framework.starter_web.public import Result, RoutePolicy
from module_member.controller.app.level.vo.experience.app_member_experience_record_resp_vo import (
    AppMemberExperienceRecordRespVO,
)
from module_member.service.level.member_experience_record_service import (
    MemberExperienceRecordService,
)

app_member_experience_record_controller = APIRouter(
    prefix="/experience-record", tags=["用户 App - 会员经验记录"]
)


class AppMemberExperienceRecordController:
    """用户 App 端会员经验记录控制器。"""

    @staticmethod
    @app_member_experience_record_controller.get("/page", summary="获得本人会员经验记录分页")
    @RoutePolicy(domain="member", realm=SecurityRealm.ACCOUNT)
    async def get_experience_record_page(
        page_req_vo: PageQuery = Query(),
        experience_record_service: MemberExperienceRecordService = Depends(
            DiDependency(MemberExperienceRecordService)
        ),
        security: SecurityContext = Depends(DiDependency(SecurityContext)),
    ) -> Result[PageResult[AppMemberExperienceRecordRespVO]]:
        """仅查询当前登录会员本人的经验记录分页。"""
        user_id = int(security.require().account_id)
        page_result = await experience_record_service.get_user_experience_record_page(
            user_id, page_req_vo
        )
        return Result.success(data=page_result.convert(AppMemberExperienceRecordRespVO))
