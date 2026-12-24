from fastapi import APIRouter, Depends, Query

from framework.common.page import PageResult
from framework.common.schemas.request import IdReqVO
from framework.starter_di.public import DiDependency
from framework.starter_security.public import SecurityRealm
from framework.starter_web.public import Result, RoutePolicy
from module_system.controller.app.announcement.vo.app_announcement_page_req_vo import (
    AppAnnouncementPageReqVO,
)
from module_system.controller.app.announcement.vo.app_announcement_resp_vo import (
    AppAnnouncementRespVO,
)
from module_system.service.announcement.announcement_service import AnnouncementService

app_announcement_controller = APIRouter(prefix="/announcement", tags=["用户 App - 通知公告"])


class AppAnnouncementController:
    @staticmethod
    @app_announcement_controller.get("/page", summary="获得通知公告分页")
    @RoutePolicy(domain="member", realm=SecurityRealm.ACCOUNT)
    async def get_announcement_page(
        page_req_vo: AppAnnouncementPageReqVO = Query(),
        announcement_service: AnnouncementService = Depends(DiDependency(AnnouncementService)),
    ) -> Result[PageResult[AppAnnouncementRespVO]]:
        page_result = await announcement_service.get_member_announcement_page(page_req_vo)
        return Result.success(data=page_result.convert(AppAnnouncementRespVO))

    @staticmethod
    @app_announcement_controller.get("/get", summary="获得通知公告详情")
    @RoutePolicy(domain="member", realm=SecurityRealm.ACCOUNT)
    async def get_announcement(
        req_vo: IdReqVO = Query(),
        announcement_service: AnnouncementService = Depends(DiDependency(AnnouncementService)),
    ) -> Result[AppAnnouncementRespVO]:
        announcement = await announcement_service.get_member_announcement(req_vo.id)
        return Result.success(data=AppAnnouncementRespVO.model_validate(announcement))
