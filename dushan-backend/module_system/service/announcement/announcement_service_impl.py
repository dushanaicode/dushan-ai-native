from __future__ import annotations

from datetime import datetime, timezone
from typing import override

from framework.common.enums import StatusEnum
from framework.common.exception import IllegalArgumentException, ServiceException
from framework.common.page import PageResult
from framework.starter_database.public import (
    transactional,
)
from framework.starter_di.public import (
    Inject,
    service,
)
from framework.starter_security.public import (
    SecurityContext,
)
from module_system.api.notification.dto.notice_send_dto import NoticeSendDTO
from module_system.controller.admin.announcement.vo.announcement_page_req_vo import (
    AnnouncementPageReqVO,
)
from module_system.controller.admin.announcement.vo.announcement_save_req_vo import (
    AnnouncementSaveReqVO,
)
from module_system.controller.app.announcement.vo.app_announcement_page_req_vo import (
    AppAnnouncementPageReqVO,
)
from module_system.dal.dataobject.announcement.announcement_do import AnnouncementDO
from module_system.dal.mapper.announcement.announcement_mapper import (
    AnnouncementMapper,
)
from module_system.definitions.constants.error_code_constants import ErrorCodeConstants
from module_system.definitions.enums.announcement.announcement_status_enum import (
    AnnouncementStatusEnum,
)
from module_system.definitions.enums.announcement.announcement_visible_scope_enum import (
    AnnouncementVisibleScopeEnum,
)
from module_system.definitions.enums.notification.notification_channel_enum import (
    NotificationChannelEnum,
)
from module_system.service.announcement.announcement_service import (
    AnnouncementService,
)
from module_system.service.notification.notice_service import NoticeService
from module_system.service.notification.notice_service_impl import NoticeServiceImpl
from module_system.service.security.rich_text_policy_service import RichTextPolicyService
from module_system.service.user.admin_user_service import AdminUserService


@service(interface=AnnouncementService)
class AnnouncementServiceImpl(AnnouncementService):
    """管理公告内容、发布与过期状态。"""

    security: SecurityContext = Inject()
    announcement_mapper: AnnouncementMapper = Inject()
    notice_service: NoticeService = Inject()
    admin_user_service: AdminUserService = Inject()
    rich_text_policy: RichTextPolicyService = Inject()

    @staticmethod
    def _normalize_utc_naive(value: datetime) -> datetime:
        """将时间归一化为 UTC 朴素时间，便于与数据库列统一比较。"""
        if not isinstance(value, datetime):
            raise IllegalArgumentException(msg="公告操作时间无效")
        if value.tzinfo is None:
            return value
        return value.astimezone(timezone.utc).replace(tzinfo=None)

    @classmethod
    def _normalize_optional_utc_naive(cls, value: datetime | None) -> datetime | None:
        """将可选时间归一化为 UTC 朴素时间。"""
        if value is None:
            return None
        return cls._normalize_utc_naive(value)

    @override
    @transactional
    async def create_announcement(self, req_vo: AnnouncementSaveReqVO) -> int:
        if req_vo.status != AnnouncementStatusEnum.DRAFT.code:
            raise ServiceException(
                ErrorCodeConstants.ANNOUNCEMENT_STATUS_ERROR,
                msg="公告保存仅允许草稿状态，发布或定时发布请使用专用状态接口",
                message_key="validation.system.announcement_draft_only",
            )
        announcement = AnnouncementDO(
            **req_vo.to_write_dict(
                fields={
                    "id",
                    "title",
                    "content",
                    "is_top",
                    "status",
                    "sort",
                    "publisher",
                    "category",
                    "visible_scope",
                    "publish_time",
                    "expire_time",
                },
                exclude_unset=False,
            )
        )
        announcement.publish_time = self._normalize_optional_utc_naive(announcement.publish_time)
        announcement.expire_time = self._normalize_optional_utc_naive(announcement.expire_time)
        announcement.content = self.rich_text_policy.sanitize(announcement.content)
        await self.announcement_mapper.insert(announcement)
        return announcement.id

    @override
    @transactional
    async def update_announcement(self, req_vo: AnnouncementSaveReqVO) -> bool:
        if req_vo.status != AnnouncementStatusEnum.DRAFT.code:
            raise ServiceException(
                ErrorCodeConstants.ANNOUNCEMENT_STATUS_ERROR,
                msg="公告保存仅允许草稿状态，发布或定时发布请使用专用状态接口",
                message_key="validation.system.announcement_draft_only",
            )
        existing = await self.announcement_mapper.select_for_update(req_vo.id)
        if existing is None:
            raise ServiceException(ErrorCodeConstants.ANNOUNCEMENT_NOT_FOUND)
        if existing.status not in (
            AnnouncementStatusEnum.DRAFT.code,
            AnnouncementStatusEnum.WAIT_PUBLISH.code,
        ):
            raise ServiceException(
                ErrorCodeConstants.ANNOUNCEMENT_STATUS_ERROR,
                msg="仅草稿或待发布状态的公告允许修改",
                message_key="system.announcement.edit_status",
            )
        values = req_vo.to_write_dict(
            fields={
                "id",
                "title",
                "content",
                "is_top",
                "status",
                "sort",
                "publisher",
                "category",
                "visible_scope",
                "publish_time",
                "expire_time",
            },
        )
        for field in ("publish_time", "expire_time"):
            if field in values:
                values[field] = self._normalize_optional_utc_naive(values[field])
        publish = values.get("publish_time", existing.publish_time)
        expire = values.get("expire_time", existing.expire_time)
        if publish is not None and expire is not None and expire < publish:
            raise IllegalArgumentException(
                msg="过期时间不能早于发布时间",
                message_key="validation.system.expiry_before_publish",
            )
        values["content"] = self.rich_text_policy.sanitize(values["content"])
        await self.announcement_mapper.update_by_id(AnnouncementDO(**values))
        return True

    @override
    @transactional
    async def delete_announcement(self, id: int) -> bool:
        await self._validate_exists(id)
        await self.announcement_mapper.delete_by_id(id)
        return True

    @override
    @transactional
    async def delete_announcement_batch(self, ids: list[int]) -> int:
        if not ids:
            raise IllegalArgumentException(
                msg="公告编号列表不能为空", message_key="system.announcement.ids_required"
            )
        return await self.announcement_mapper.delete_by_ids(ids)

    @override
    async def get_announcement(self, id: int) -> AnnouncementDO:
        return await self._validate_exists(id)

    @override
    async def get_announcement_page(
        self, page_req_vo: AnnouncementPageReqVO
    ) -> PageResult[AnnouncementDO]:
        return await self.announcement_mapper.select_page(page_req_vo)

    @override
    async def get_member_announcement_page(
        self, page_req_vo: AppAnnouncementPageReqVO
    ) -> PageResult[AnnouncementDO]:
        current_time = datetime.now(timezone.utc).replace(tzinfo=None)
        return await self.announcement_mapper.select_member_page(page_req_vo, current_time)

    @override
    async def get_member_announcement(self, id: int) -> AnnouncementDO:
        current_time = datetime.now(timezone.utc).replace(tzinfo=None)
        announcement = await self.announcement_mapper.select_member_by_id(id, current_time)
        if announcement is None:
            raise ServiceException(ErrorCodeConstants.ANNOUNCEMENT_NOT_FOUND)
        return announcement

    @override
    async def expire_announcements(self, current_time: datetime) -> int:
        normalized_now = self._normalize_utc_naive(current_time)
        return await self.announcement_mapper.expire_published(normalized_now)

    @override
    @transactional
    async def schedule_announcement_publish(self, id: int) -> bool:
        announcement = await self.announcement_mapper.select_for_update(id)
        if announcement is None:
            raise ServiceException(ErrorCodeConstants.ANNOUNCEMENT_NOT_FOUND)
        if announcement.status != AnnouncementStatusEnum.DRAFT.code:
            raise ServiceException(
                ErrorCodeConstants.ANNOUNCEMENT_STATUS_ERROR,
                msg="只有草稿状态的公告才能设置定时发布",
                message_key="system.announcement.schedule_status",
            )
        if announcement.publish_time is None:
            raise ServiceException(ErrorCodeConstants.ANNOUNCEMENT_PUBLISH_TIME_REQUIRED)
        current_time = datetime.now(timezone.utc).replace(tzinfo=None)
        publish_time = self._normalize_utc_naive(announcement.publish_time)
        expire_time = self._normalize_optional_utc_naive(announcement.expire_time)
        if publish_time <= current_time:
            raise ServiceException(ErrorCodeConstants.ANNOUNCEMENT_PUBLISH_TIME_INVALID)
        if expire_time is not None and expire_time <= publish_time:
            raise ServiceException(
                ErrorCodeConstants.ANNOUNCEMENT_PUBLISH_TIME_INVALID,
                msg="过期时间必须晚于发布时间",
                message_key="system.announcement.expiry_invalid",
            )
        announcement.status = AnnouncementStatusEnum.WAIT_PUBLISH.code
        announcement.publish_time = publish_time
        announcement.expire_time = expire_time
        await self.announcement_mapper.update_by_id(announcement)
        return True

    @override
    async def publish_due_announcements(self, current_time: datetime) -> int:
        """查询到期公告并逐条在独立行锁事务中重查状态和期限后发布。"""
        normalized_now = self._normalize_utc_naive(current_time)
        published = 0
        for announcement in await self.announcement_mapper.select_pending_announcements(
            normalized_now
        ):
            published += int(
                await self._publish_scheduled_announcement(announcement.id, normalized_now)
            )
        return published

    @transactional
    async def _publish_scheduled_announcement(self, id: int, current_time: datetime) -> bool:
        """定时发布在加行锁后重查实时状态、发布时间与有效期，拦截并发撤回、延后和已过期公告。"""
        announcement = await self.announcement_mapper.select_for_update(id)
        if announcement is None:
            return False
        if announcement.status != AnnouncementStatusEnum.WAIT_PUBLISH.code:
            return False
        publish_time = self._normalize_optional_utc_naive(announcement.publish_time)
        if publish_time is None or publish_time > current_time:
            return False
        expire_time = self._normalize_optional_utc_naive(announcement.expire_time)
        if expire_time is not None and expire_time <= current_time:
            announcement.status = AnnouncementStatusEnum.EXPIRED.code
            await self.announcement_mapper.update_by_id(announcement)
            return False
        announcement.status = AnnouncementStatusEnum.PUBLISHED.code
        announcement.publish_time = current_time
        await self.announcement_mapper.update_by_id(announcement)
        if announcement.visible_scope in (
            AnnouncementVisibleScopeEnum.ALL.code,
            AnnouncementVisibleScopeEnum.ADMIN.code,
        ):
            await self._publish_announcement_notice(announcement)
        return True

    @override
    @transactional
    async def publish_announcement(self, id: int) -> bool:
        """手动发布事务：加行锁校验草稿/待发布状态与有效期，重复发布保持幂等。"""
        announcement = await self.announcement_mapper.select_for_update(id)
        if announcement is None:
            raise ServiceException(ErrorCodeConstants.ANNOUNCEMENT_NOT_FOUND)
        if announcement.status == AnnouncementStatusEnum.PUBLISHED.code:
            return False
        if announcement.status not in (
            AnnouncementStatusEnum.DRAFT.code,
            AnnouncementStatusEnum.WAIT_PUBLISH.code,
        ):
            raise ServiceException(
                ErrorCodeConstants.ANNOUNCEMENT_STATUS_ERROR,
                msg="只有草稿或待发布状态的公告才能发布",
                message_key="system.announcement.publish_status",
            )
        now = datetime.now(timezone.utc).replace(tzinfo=None)
        expire_time = self._normalize_optional_utc_naive(announcement.expire_time)
        if expire_time is not None and expire_time <= now:
            raise ServiceException(
                ErrorCodeConstants.ANNOUNCEMENT_STATUS_ERROR,
                msg="公告已过有效期，不能发布",
                message_key="system.announcement.expired",
            )
        announcement.status = AnnouncementStatusEnum.PUBLISHED.code
        announcement.publish_time = now
        await self.announcement_mapper.update_by_id(announcement)
        if announcement.visible_scope in (
            AnnouncementVisibleScopeEnum.ALL.code,
            AnnouncementVisibleScopeEnum.ADMIN.code,
        ):
            await self._publish_announcement_notice(announcement)
        return True

    async def _publish_announcement_notice(self, announcement: AnnouncementDO) -> None:
        """为启用的后台用户创建公告站内信。"""
        users = await self.admin_user_service.get_user_list_by_status(StatusEnum.ENABLE.code)
        user_ids = [user.id for user in users]
        if not user_ids:
            raise ServiceException(ErrorCodeConstants.NOTICE_SEND_USER_NOT_EXISTS)
        publisher_info = await NoticeServiceImpl.build_publisher_info(
            self.security, self.admin_user_service
        )
        await self.notice_service.send_notice_direct(
            NoticeSendDTO(
                title=announcement.title,
                content=announcement.content,
                user_ids=user_ids,
                channels=[NotificationChannelEnum.INTERNAL.code],
                publisher_info=publisher_info,
                notice_code="system_announcement_publish",
            )
        )

    async def _validate_exists(self, id: int) -> AnnouncementDO:
        """校验公告是否存在"""
        announcement = await self.announcement_mapper.select_by_id(id)
        if not announcement:
            raise ServiceException(ErrorCodeConstants.ANNOUNCEMENT_NOT_FOUND)
        return announcement
