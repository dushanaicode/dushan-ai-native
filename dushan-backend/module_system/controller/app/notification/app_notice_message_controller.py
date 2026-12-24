from fastapi import APIRouter, Depends, Query

from framework.common.enums import UserTypeEnum
from framework.common.exception import ServiceException
from framework.common.page import PageResult
from framework.common.schemas.request import IdReqVO
from framework.starter_di.public import DiDependency
from framework.starter_security.public import SecurityContext, SecurityRealm
from framework.starter_web.public import AccessLogPolicy, Result, RoutePolicy
from module_system.controller.app.notification.vo.app_notice_message_my_page_req_vo import (
    AppNoticeMessageMyPageReqVO,
)
from module_system.controller.app.notification.vo.app_notice_message_resp_vo import (
    AppNoticeMessageRespVO,
)
from module_system.controller.app.notification.vo.app_notice_message_update_read_req_vo import (
    AppNoticeMessageUpdateReadReqVO,
)
from module_system.controller.app.notification.vo.app_notice_publisher_info_vo import (
    AppNoticePublisherInfoVO,
)
from module_system.dal.dataobject.notification.notice_message_do import NoticeMessageDO
from module_system.definitions.constants.error_code_constants import ErrorCodeConstants
from module_system.service.notification.notice_message_service import NoticeMessageService

app_notice_message_controller = APIRouter(
    prefix="/notification/message", tags=["用户 App - 我的站内信"]
)
MEMBER_USER_TYPE = UserTypeEnum.MEMBER.code


class AppNoticeMessageController:
    @staticmethod
    def _to_resp_vo(message: NoticeMessageDO) -> AppNoticeMessageRespVO:
        """将站内信实体转换为会员端响应，仅透出发布人昵称与头像。"""
        publisher_info = (
            None
            if message.publisher_info is None
            else AppNoticePublisherInfoVO(
                nickname=message.publisher_info.get("nickname"),
                avatar=message.publisher_info.get("avatar"),
            )
        )
        return AppNoticeMessageRespVO(
            id=message.id,
            user_id=message.user_id,
            user_type=message.user_type,
            notice_id=message.notice_id,
            notice_title=message.notice_title,
            notice_content=message.notice_content,
            notice_type=message.notice_type,
            read_status=message.read_status,
            read_time=message.read_time,
            create_time=message.create_time,
            publisher_info=publisher_info,
        )

    @staticmethod
    @app_notice_message_controller.get("/my-page", summary="获得我的站内信分页")
    @RoutePolicy(domain="member", realm=SecurityRealm.ACCOUNT)
    async def get_my_notice_message_page(
        page_req_vo: AppNoticeMessageMyPageReqVO = Query(),
        service: NoticeMessageService = Depends(DiDependency(NoticeMessageService)),
        security: SecurityContext = Depends(DiDependency(SecurityContext)),
    ) -> Result[PageResult[AppNoticeMessageRespVO]]:
        user_id = int(security.require().account_id)
        page_result = await service.get_my_notice_message_page(
            page_req_vo, user_id, MEMBER_USER_TYPE
        )
        return Result.success(data=page_result.map(AppNoticeMessageController._to_resp_vo))

    @staticmethod
    @app_notice_message_controller.get("/get", summary="获得我的站内信详情")
    @RoutePolicy(domain="member", realm=SecurityRealm.ACCOUNT)
    async def get_my_notice_message(
        req_vo: IdReqVO = Query(),
        service: NoticeMessageService = Depends(DiDependency(NoticeMessageService)),
        security: SecurityContext = Depends(DiDependency(SecurityContext)),
    ) -> Result[AppNoticeMessageRespVO]:
        user_id = int(security.require().account_id)
        message = await service.get_my_notice_message(req_vo.id, user_id, MEMBER_USER_TYPE)
        if message is None:
            raise ServiceException(ErrorCodeConstants.NOTICE_MESSAGE_NOT_FOUND)
        return Result.success(data=AppNoticeMessageController._to_resp_vo(message))

    @staticmethod
    @app_notice_message_controller.get("/get-unread-count", summary="获得我的未读站内信数量")
    @RoutePolicy(domain="member", realm=SecurityRealm.ACCOUNT)
    @AccessLogPolicy(enabled=False)
    async def get_unread_notice_message_count(
        service: NoticeMessageService = Depends(DiDependency(NoticeMessageService)),
        security: SecurityContext = Depends(DiDependency(SecurityContext)),
    ) -> Result[int]:
        user_id = int(security.require().account_id)
        count = await service.get_unread_notice_message_count(user_id, MEMBER_USER_TYPE)
        return Result.success(data=count)

    @staticmethod
    @app_notice_message_controller.put("/update-read", summary="标记站内信为已读")
    @RoutePolicy(domain="member", realm=SecurityRealm.ACCOUNT)
    async def update_notice_message_read(
        req_vo: AppNoticeMessageUpdateReadReqVO,
        service: NoticeMessageService = Depends(DiDependency(NoticeMessageService)),
        security: SecurityContext = Depends(DiDependency(SecurityContext)),
    ) -> Result[bool]:
        user_id = int(security.require().account_id)
        await service.update_notice_message_read(req_vo.ids, user_id, MEMBER_USER_TYPE)
        return Result.success(data=True)

    @staticmethod
    @app_notice_message_controller.put("/update-all-read", summary="标记所有站内信为已读")
    @RoutePolicy(domain="member", realm=SecurityRealm.ACCOUNT)
    async def update_all_notice_message_read(
        service: NoticeMessageService = Depends(DiDependency(NoticeMessageService)),
        security: SecurityContext = Depends(DiDependency(SecurityContext)),
    ) -> Result[bool]:
        user_id = int(security.require().account_id)
        await service.update_all_notice_message_read(user_id, MEMBER_USER_TYPE)
        return Result.success(data=True)
