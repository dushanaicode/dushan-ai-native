from __future__ import annotations

from typing import override

from loguru import logger
from sqlalchemy import select

from framework.common.enums import UserTypeEnum
from framework.common.exception import NotFoundException
from framework.common.page import PageResult
from framework.starter_database.public import (
    transactional,
)
from framework.starter_di.public import (
    Inject,
    service,
)
from module_system.controller.admin.notification.vo.notice_log.notice_log_page_req_vo import (
    NoticeLogPageReqVO,
)
from module_system.dal.dataobject.notification.notice_log_do import NoticeLogDO
from module_system.dal.dataobject.notification.notice_message_do import NoticeMessageDO
from module_system.dal.mapper.notification.notice_log_mapper import (
    NoticeLogMapper,
)
from module_system.dal.mapper.notification.notice_message_mapper import (
    NoticeMessageMapper,
)
from module_system.definitions.enums.notification.notice_push_status_enum import (
    NoticePushStatusEnum,
)
from module_system.service.notification.bo.notice_log_create_bo import NoticeLogCreateBO
from module_system.service.notification.bo.notice_log_result_bo import NoticeLogResultBO
from module_system.service.notification.notice_log_service import (
    NoticeLogService,
)
from module_system.service.workload.system_workload_service import SystemWorkloadService


@service(interface=NoticeLogService)
class NoticeLogServiceImpl(NoticeLogService):
    """通知日志服务实现类"""

    MEMBER_NOTICE_LOG_READ_CAPABILITY = "system.notification.member.log.read"

    notice_log_mapper: NoticeLogMapper = Inject()
    notice_message_mapper: NoticeMessageMapper = Inject()
    workloads: SystemWorkloadService = Inject()

    @override
    @transactional
    async def create_notice_log(self, req: NoticeLogCreateBO) -> int:
        notice_log = NoticeLogDO(
            notice_id=req.notice_id,
            notice_title=req.notice_title,
            notice_type=req.notice_type,
            push_target_type=req.push_target_type,
            target_user_ids=req.target_user_ids,
            target_dept_ids=req.target_dept_ids,
            target_dept_names=req.target_dept_names,
            push_channels=req.push_channels,
            total_count=req.total_count,
            success_count=0,
            fail_count=0,
            partial_fail_count=0,
            skipped_count=0,
            partial_skipped_count=0,
            unknown_count=0,
            final_delivered_count=0,
            push_status=NoticePushStatusEnum.PUSHING.code,
            publisher_info=req.publisher_info,
        )
        await self.notice_log_mapper.insert(notice_log)
        logger.debug(
            f"【NoticeLogServiceImpl】创建通知日志, ID: {notice_log.id}, 通知ID: {req.notice_id}, 总人数: {req.total_count}"
        )
        return notice_log.id

    @override
    @transactional
    async def update_notice_log_result(self, req: NoticeLogResultBO) -> None:
        notice_log = await self.notice_log_mapper.select_by_id(req.notice_log_id)
        if notice_log is None:
            raise NotFoundException(msg=f"通知推送日志不存在：{req.notice_log_id}")
        has_issue = req.fail_count > 0 or req.partial_fail_count > 0 or req.unknown_count > 0
        if req.delivered_count == 0:
            push_status = NoticePushStatusEnum.ALL_FAILED.code
        elif not has_issue:
            push_status = NoticePushStatusEnum.ALL_SUCCESS.code
        else:
            push_status = NoticePushStatusEnum.PARTIAL_FAIL.code
        notice_log.success_count = req.success_count
        notice_log.fail_count = req.fail_count
        notice_log.partial_fail_count = req.partial_fail_count
        notice_log.skipped_count = req.skipped_count
        notice_log.partial_skipped_count = req.partial_skipped_count
        notice_log.unknown_count = req.unknown_count
        notice_log.final_delivered_count = req.final_delivered_count
        notice_log.push_status = push_status
        await self.notice_log_mapper.update_by_id(notice_log)

    @override
    async def get_notice_log_page(self, req_vo: NoticeLogPageReqVO) -> PageResult[NoticeLogDO]:
        return await self.notice_log_mapper.select_page(req_vo)

    @override
    async def get_notice_log(self, notice_log_id: int) -> NoticeLogDO | None:
        return await self.notice_log_mapper.select_by_id(notice_log_id)

    @override
    async def get_notice_log_messages(self, notice_log_id: int) -> list[NoticeMessageDO]:
        """获取某个推送批次下的站内信明细：管理员消息沿用数据权限，会员消息经工作负载读取。"""
        admin_stmt = (
            select(NoticeMessageDO)
            .where(
                NoticeMessageDO.notice_log_id == notice_log_id,
                NoticeMessageDO.user_type == UserTypeEnum.ADMIN.code,
                NoticeMessageDO.deleted.is_(False),
            )
            .order_by(NoticeMessageDO.id.asc())
        )
        admin_result = await self.notice_message_mapper.read(admin_stmt)
        admin_messages = list(admin_result.scalars().all())

        member_stmt = (
            select(NoticeMessageDO)
            .where(
                NoticeMessageDO.notice_log_id == notice_log_id,
                NoticeMessageDO.user_type == UserTypeEnum.MEMBER.code,
                NoticeMessageDO.deleted.is_(False),
            )
            .order_by(NoticeMessageDO.id.asc())
        )
        async with self.workloads.scope(self.MEMBER_NOTICE_LOG_READ_CAPABILITY):
            member_result = await self.notice_message_mapper.read(member_stmt)
            member_messages = list(member_result.scalars().all())

        if not member_messages:
            return admin_messages
        if not admin_messages:
            return member_messages
        return sorted((*admin_messages, *member_messages), key=lambda item: item.id)
