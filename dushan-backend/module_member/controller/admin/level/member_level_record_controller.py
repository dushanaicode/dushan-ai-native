from fastapi import APIRouter, Depends, Query

from framework.common.exception import ServiceException
from framework.common.page import PageResult
from framework.common.schemas.request import IdReqVO
from framework.starter_di.public import DiDependency
from framework.starter_security.public import SecurityRealm
from framework.starter_web.public import Result, RoutePolicy
from module_member.controller.admin.level.vo.record.member_level_record_page_req_vo import (
    MemberLevelRecordPageReqVO,
)
from module_member.controller.admin.level.vo.record.member_level_record_resp_vo import (
    MemberLevelRecordRespVO,
)
from module_member.convert.level.member_level_record_convert import MemberLevelRecordConvert
from module_member.definitions.constants.error_code_constants import ErrorCodeConstants
from module_member.service.level.member_level_record_service import MemberLevelRecordService

member_level_record_controller = APIRouter(prefix="/level-record", tags=["管理后台 - 会员等级记录"])


class MemberLevelRecordController:
    """管理后台 - 会员等级变更记录只读控制器。"""

    @staticmethod
    @member_level_record_controller.get("/get", summary="获得会员等级记录")
    @RoutePolicy(
        permissions=("member:level-record:query",),
        realm=SecurityRealm.ACCOUNT,
    )
    async def get_level_record(
        req_vo: IdReqVO = Query(),
        level_record_service: MemberLevelRecordService = Depends(
            DiDependency(MemberLevelRecordService)
        ),
    ) -> Result[MemberLevelRecordRespVO]:
        """按编号查询会员等级变更记录详情。"""
        record = await level_record_service.get_level_record(req_vo.id)
        if record is None:
            raise ServiceException(ErrorCodeConstants.LEVEL_RECORD_NOT_EXISTS)
        nickname_map = await level_record_service.get_user_nickname_map({record.user_id})
        return Result.success(
            data=MemberLevelRecordConvert.to_resp_vo(record, nickname_map.get(record.user_id))
        )

    @staticmethod
    @member_level_record_controller.get("/page", summary="获得会员等级记录分页")
    @RoutePolicy(
        permissions=("member:level-record:query",),
        realm=SecurityRealm.ACCOUNT,
    )
    async def get_level_record_page(
        page_req_vo: MemberLevelRecordPageReqVO = Query(),
        level_record_service: MemberLevelRecordService = Depends(
            DiDependency(MemberLevelRecordService)
        ),
    ) -> Result[PageResult[MemberLevelRecordRespVO]]:
        """分页查询会员等级变更记录并批量拼装会员昵称。"""
        page_result = await level_record_service.get_level_record_page(page_req_vo)
        if not page_result.items:
            return Result.success(data=PageResult.empty(total=page_result.total))
        user_ids = {item.user_id for item in page_result.items}
        nickname_map = await level_record_service.get_user_nickname_map(user_ids)
        return Result.success(data=MemberLevelRecordConvert.convert_page(page_result, nickname_map))
