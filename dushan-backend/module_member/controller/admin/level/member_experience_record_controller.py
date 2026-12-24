from fastapi import APIRouter, Depends, Query

from framework.common.exception import ServiceException
from framework.common.page import PageResult
from framework.common.schemas.request import IdReqVO
from framework.starter_di.public import DiDependency
from framework.starter_security.public import SecurityRealm
from framework.starter_web.public import Result, RoutePolicy
from module_member.controller.admin.level.vo.experience.member_experience_record_page_req_vo import (
    MemberExperienceRecordPageReqVO,
)
from module_member.controller.admin.level.vo.experience.member_experience_record_resp_vo import (
    MemberExperienceRecordRespVO,
)
from module_member.convert.level.member_experience_record_convert import (
    MemberExperienceRecordConvert,
)
from module_member.definitions.constants.error_code_constants import ErrorCodeConstants
from module_member.service.level.member_experience_record_service import (
    MemberExperienceRecordService,
)

member_experience_record_controller = APIRouter(
    prefix="/experience-record", tags=["管理后台 - 会员经验记录"]
)


class MemberExperienceRecordController:
    """管理后台 - 会员经验记录只读控制器。"""

    @staticmethod
    @member_experience_record_controller.get("/get", summary="获得会员经验记录")
    @RoutePolicy(
        permissions=("member:experience-record:query",),
        realm=SecurityRealm.ACCOUNT,
    )
    async def get_experience_record(
        req_vo: IdReqVO = Query(),
        experience_service: MemberExperienceRecordService = Depends(
            DiDependency(MemberExperienceRecordService)
        ),
    ) -> Result[MemberExperienceRecordRespVO]:
        """按编号查询会员经验记录详情。"""
        record = await experience_service.get_experience_record(req_vo.id)
        if record is None:
            raise ServiceException(ErrorCodeConstants.EXPERIENCE_RECORD_NOT_EXISTS)
        nickname_map = await experience_service.get_user_nickname_map({record.user_id})
        return Result.success(
            data=MemberExperienceRecordConvert.to_resp_vo(record, nickname_map.get(record.user_id))
        )

    @staticmethod
    @member_experience_record_controller.get("/page", summary="获得会员经验记录分页")
    @RoutePolicy(
        permissions=("member:experience-record:query",),
        realm=SecurityRealm.ACCOUNT,
    )
    async def get_experience_record_page(
        page_req_vo: MemberExperienceRecordPageReqVO = Query(),
        experience_service: MemberExperienceRecordService = Depends(
            DiDependency(MemberExperienceRecordService)
        ),
    ) -> Result[PageResult[MemberExperienceRecordRespVO]]:
        """分页查询会员经验记录并批量拼装会员昵称。"""
        page_result = await experience_service.get_experience_record_page(page_req_vo)
        if not page_result.items:
            return Result.success(data=PageResult.empty(total=page_result.total))
        user_ids = {item.user_id for item in page_result.items}
        nickname_map = await experience_service.get_user_nickname_map(user_ids)
        return Result.success(
            data=MemberExperienceRecordConvert.convert_page(page_result, nickname_map)
        )
