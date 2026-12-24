from fastapi import APIRouter, Depends, Query

from framework.common.enums import UserTypeEnum
from framework.common.page import PageResult
from framework.common.schemas.request import IdReqVO
from framework.starter_di.public import (
    ApplicationContext,
    DiDependency,
)
from framework.starter_security.public import (
    SecurityRealm,
)
from framework.starter_web.public import (
    Result,
    RoutePolicy,
)
from module_system.api.user.admin_user_api import AdminUserApi
from module_system.controller.admin.notification.vo.notice_log.notice_log_detail_resp_vo import (
    NoticeLogDetailRespVO,
)
from module_system.controller.admin.notification.vo.notice_log.notice_log_page_req_vo import (
    NoticeLogPageReqVO,
)
from module_system.controller.admin.notification.vo.notice_log.notice_log_resp_vo import (
    NoticeLogRespVO,
)
from module_system.convert.notification.notice_log_convert import NoticeLogConvert
from module_system.dal.dataobject.notification.notice_log_do import NoticeLogDO
from module_system.service.notification.notice_log_service import (
    NoticeLogService,
)
from module_system.spi.member.dto.member_recipient_dto import MemberRecipientDTO
from module_system.spi.member.member_recipient_provider import MemberRecipientProvider

notice_log_controller = APIRouter(prefix="/notification/log", tags=["System - 通知日志管理"])


class NoticeLogController:
    @staticmethod
    @notice_log_controller.get("/page", summary="获得通知日志分页")
    @RoutePolicy(
        permissions=("system:notification:log:query",),
        realm=SecurityRealm.ACCOUNT,
    )
    async def get_notice_log_page(
        page_req_vo: NoticeLogPageReqVO = Query(),
        service: NoticeLogService = Depends(DiDependency(NoticeLogService)),
    ) -> Result[PageResult[NoticeLogRespVO]]:
        page_result: PageResult[NoticeLogDO] = await service.get_notice_log_page(page_req_vo)
        resp_vo: PageResult[NoticeLogRespVO] = page_result.convert(NoticeLogRespVO)
        return Result.success(data=resp_vo)

    @staticmethod
    @notice_log_controller.get("/get", summary="获得通知日志详情（含消息明细）")
    @RoutePolicy(
        permissions=("system:notification:log:query",),
        realm=SecurityRealm.ACCOUNT,
    )
    async def get_notice_log_detail(
        req_vo: IdReqVO = Query(),
        service: NoticeLogService = Depends(DiDependency(NoticeLogService)),
        user_api: AdminUserApi = Depends(DiDependency(AdminUserApi)),
    ) -> Result[NoticeLogDetailRespVO]:
        notice_log = await service.get_notice_log(req_vo.id)
        if notice_log is None:
            return Result.success(data=None)
        messages = await service.get_notice_log_messages(req_vo.id)
        admin_user_ids = list(
            {msg.user_id for msg in messages if msg.user_type == UserTypeEnum.ADMIN.code}
        )
        member_user_ids = list(
            {msg.user_id for msg in messages if msg.user_type == UserTypeEnum.MEMBER.code}
        )
        user_map = await user_api.get_user_map(admin_user_ids) if admin_user_ids else {}
        member_map: dict[int, MemberRecipientDTO] = {}
        if member_user_ids:
            provider = ApplicationContext.current().container.get_optional(MemberRecipientProvider)
            if provider is not None:
                members = await provider.get_recipients_by_ids(member_user_ids)
                member_map = {member.id: member for member in members}
        detail = NoticeLogConvert.convert_detail(notice_log, messages, user_map, member_map)
        return Result.success(data=detail)
