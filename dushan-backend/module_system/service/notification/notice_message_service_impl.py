from __future__ import annotations

from typing import Collection, override

from sqlalchemy import select

from framework.common.page import PageResult
from framework.starter_database.public import (
    transactional,
)
from framework.starter_di.public import (
    Inject,
    service,
)
from module_system.controller.admin.notification.vo.notice_message.notice_message_my_page_req_vo import (
    NoticeMessageMyPageReqVO,
)
from module_system.controller.admin.notification.vo.notice_message.notice_message_page_req_vo import (
    NoticeMessagePageReqVO,
)
from module_system.controller.app.notification.vo.app_notice_message_my_page_req_vo import (
    AppNoticeMessageMyPageReqVO,
)
from module_system.dal.dataobject.notification.notice_message_do import NoticeMessageDO
from module_system.dal.mapper.notification.notice_message_mapper import (
    NoticeMessageMapper,
)
from module_system.service.notification.bo.notice_message_create_bo import NoticeMessageCreateBO
from module_system.service.notification.notice_message_service import (
    NoticeMessageService,
)
from module_system.service.security.rich_text_policy_service import RichTextPolicyService


@service(interface=NoticeMessageService)
class NoticeMessageServiceImpl(NoticeMessageService):
    """站内信服务实现类"""

    notice_message_mapper: NoticeMessageMapper = Inject()
    rich_text_policy: RichTextPolicyService = Inject()

    @override
    def sanitize_notice_content(self, content: str) -> str:
        """按富文本安全策略净化站内信正文，供批量创建前预计算复用。"""
        return self.rich_text_policy.sanitize(content)

    @override
    @transactional
    async def create_notice_message(self, req: NoticeMessageCreateBO) -> int:
        notice_content = (
            self.sanitize_notice_content(req.notice.content)
            if req.sanitized_content is None
            else req.sanitized_content
        )
        message = NoticeMessageDO(
            user_id=req.user_id,
            user_type=req.user_type,
            notice_id=req.notice.id,
            notice_log_id=req.notice_log_id,
            publisher_info=None
            if req.publisher_info is None
            else req.publisher_info.to_storage_dict(),
            notice_title=req.notice.title,
            notice_content=notice_content,
            notice_type=req.notice.type,
            sent_channels=req.sent_channels,
            read_status=False,
        )
        await self.notice_message_mapper.insert(message)
        return message.id

    @override
    async def find_committed_notice_message_id(
        self, notice_log_id: int, user_type: int, user_id: int
    ) -> int | None:
        """从主库按推送日志、主体域与收件人核对唯一已提交的站内信编号。"""
        stmt = (
            select(NoticeMessageDO.id)
            .where(
                NoticeMessageDO.notice_log_id == notice_log_id,
                NoticeMessageDO.user_type == user_type,
                NoticeMessageDO.user_id == user_id,
                NoticeMessageDO.deleted.is_(False),
            )
            .limit(2)
        )
        rows = list((await self.notice_message_mapper.read_from_primary(stmt)).scalars().all())
        if len(rows) == 1:
            return int(rows[0])
        return None

    @override
    async def get_notice_message_page(
        self, req_vo: NoticeMessagePageReqVO
    ) -> PageResult[NoticeMessageDO]:
        return await self.notice_message_mapper.select_page(req_vo)

    @override
    async def get_my_notice_message_page(
        self,
        req_vo: NoticeMessageMyPageReqVO | AppNoticeMessageMyPageReqVO,
        user_id: int,
        user_type: int,
    ) -> PageResult[NoticeMessageDO]:
        return await self.notice_message_mapper.select_page_my(req_vo, user_id, user_type)

    @override
    async def get_notice_message(self, id: int) -> NoticeMessageDO | None:
        return await self.notice_message_mapper.select_by_id(id)

    @override
    async def get_my_notice_message(
        self, id: int, user_id: int, user_type: int
    ) -> NoticeMessageDO | None:
        return await self.notice_message_mapper.select_my(id, user_id, user_type)

    @override
    async def get_unread_notice_message_list(
        self, user_id: int, user_type: int, size: int
    ) -> list[NoticeMessageDO]:
        return await self.notice_message_mapper.select_unread_list_by_user_id_and_user_type(
            user_id, user_type, size
        )

    @override
    async def get_unread_notice_message_count(self, user_id: int, user_type: int) -> int:
        return await self.notice_message_mapper.select_unread_count_by_user_id_and_user_type(
            user_id, user_type
        )

    @override
    @transactional
    async def update_notice_message_read(
        self, ids: Collection[int], user_id: int, user_type: int
    ) -> int:
        return await self.notice_message_mapper.update_list_read(ids, user_id, user_type)

    @override
    @transactional
    async def update_all_notice_message_read(self, user_id: int, user_type: int) -> int:
        return await self.notice_message_mapper.update_list_read_all(user_id, user_type)
