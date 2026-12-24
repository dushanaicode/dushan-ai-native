from __future__ import annotations

from collections.abc import Callable
from typing import Any, override

from loguru import logger

from framework.common.enums import BuiltinTypeEnum, StatusEnum, UserTypeEnum
from framework.common.exception import (
    FieldError,
    GlobalErrorCodeConstants,
    IllegalArgumentException,
    ServiceException,
)
from framework.common.page import PageResult
from framework.starter_database.public import (
    transactional,
)
from framework.starter_di.public import (
    ApplicationContext,
    Inject,
    service,
)
from framework.starter_i18n.public import I18nTranslator
from framework.starter_security.public import (
    SecurityContext,
)
from framework.starter_web.public import RequestContext
from module_system.api.notification.dto.notice_send_dto import NoticeSendDTO
from module_system.controller.admin.notification.vo.notice.notice_page_req_vo import NoticePageReqVO
from module_system.controller.admin.notification.vo.notice.notice_save_req_vo import NoticeSaveReqVO
from module_system.controller.admin.notification.vo.notice.notice_send_req_vo import NoticeSendReqVO
from module_system.controller.admin.notification.vo.notice.notice_send_resp_vo import (
    NoticeSendChannelRespVO,
    NoticeSendRespVO,
)
from module_system.dal.dataobject.notification.notice_do import NoticeDO
from module_system.dal.mapper.notification.notice_mapper import (
    NoticeMapper,
)
from module_system.definitions.constants.error_code_constants import ErrorCodeConstants
from module_system.definitions.enums.notification.notice_push_target_type_enum import (
    NoticePushTargetTypeEnum,
)
from module_system.definitions.enums.notification.notification_channel_enum import (
    NotificationChannelEnum,
)
from module_system.definitions.enums.permission.role_code_enum import RoleCodeEnum
from module_system.framework.notification.model.notice_publisher_info_dto import (
    NoticePublisherInfoDTO,
)
from module_system.framework.notification.model.notification_dispatch_context import (
    NotificationDispatchContext,
)
from module_system.framework.notification.model.notification_recipient import NotificationRecipient
from module_system.service.dept.dept_service import DeptService
from module_system.service.notification.bo.notice_log_create_bo import NoticeLogCreateBO
from module_system.service.notification.notice_log_service import (
    NoticeLogService,
)
from module_system.service.notification.notice_service import NoticeService
from module_system.service.notification.notification_dispatch_service import (
    NotificationDispatchService,
)
from module_system.service.permission.permission_service import PermissionService
from module_system.service.security.rich_text_policy_service import RichTextPolicyService
from module_system.service.user.admin_user_service import AdminUserService
from module_system.service.workload.system_workload_service import SystemWorkloadService
from module_system.spi.member.member_recipient_provider import MemberRecipientProvider

# 仅映射系统渠道生成的固定摘要，保留渠道日志和自定义原因原文。
_CHANNEL_REASON_KEYS = {
    "通知用户类型不支持邮件渠道": "system.notice.mail_unsupported",
    "无有效邮箱地址": "system.notice.mail_no_recipients",
    "用户邮箱为空": "system.notice.mail_missing",
    "邮件 MQ 投递失败": "system.notice.mail_failed",
    "邮件 MQ 投递结果未知": "system.notice.mail_unknown",
    "短信模板编码未配置": "system.notice.sms_not_configured",
    "通知用户类型不支持短信渠道": "system.notice.sms_unsupported",
    "短信渠道已停用": "system.notice.sms_disabled",
    "用户手机号为空": "system.notice.sms_missing",
    "短信 MQ 投递失败": "system.notice.sms_failed",
    "短信 MQ 投递结果未知": "system.notice.sms_unknown",
    "渠道处理器执行结果未知": "system.notice.channel_unknown",
    "渠道前置校验拒绝": "system.notice.channel_rejected",
    "站内信记录创建失败，站内信渠道未调度": "system.notice.inbox_failed",
    "站内信创建结果未知，站内信渠道未调度，请先核实发送记录": "system.notice.inbox_unknown",
}


@service(interface=NoticeService)
class NoticeServiceImpl(NoticeService):
    MEMBER_NOTICE_PUSH_CAPABILITY = "system.notification.member.push"
    DISABLED_MEMBER_SKIP_REASON = "会员已禁用"
    DISABLED_ADMIN_SKIP_REASON = "管理员已禁用"
    MAX_EXPANDED_RECIPIENTS = 5000

    security: SecurityContext = Inject()
    workloads: SystemWorkloadService = Inject()
    "系统通知服务实现类"
    notice_mapper: NoticeMapper = Inject()
    dept_service: DeptService = Inject()
    admin_user_service: AdminUserService = Inject()
    translator: I18nTranslator = Inject()
    notification_dispatcher: NotificationDispatchService = Inject()
    notice_log_service: NoticeLogService = Inject()
    permission_service: PermissionService = Inject()
    rich_text_policy: RichTextPolicyService = Inject()

    @staticmethod
    async def build_publisher_info(
        security: SecurityContext, admin_user_service: AdminUserService
    ) -> dict[str, Any] | None:
        """根据当前管理员用户记录构造与 NoticePublisherInfoVO 对应的发布者快照。"""
        identity = security.current()
        if identity is None:
            return None
        publisher_id = int(identity.account_id)
        user = await admin_user_service.get_user(publisher_id)
        if user is None:
            raise ServiceException(ErrorCodeConstants.USER_NOT_EXISTS)
        return {
            "id": user.id,
            "username": user.username,
            "nickname": user.nickname,
            "avatar": user.avatar,
            "dept_id": None if user.dept_id is None else str(user.dept_id),
        }

    @override
    @transactional
    async def create_notice(self, create_req_vo: NoticeSaveReqVO) -> int:
        await self._validate_mail_channel_permission(create_req_vo)
        self.notification_dispatcher.validate_channels(create_req_vo.channels)
        notice = NoticeDO(
            **create_req_vo.to_write_dict(
                fields={
                    "id",
                    "title",
                    "type",
                    "user_type",
                    "channels",
                    "sms_template_code",
                    "mail_account_id",
                    "content",
                    "publisher",
                    "status",
                },
                exclude_unset=False,
            )
        )
        notice.content = self.rich_text_policy.sanitize(notice.content)
        await self.notice_mapper.insert(notice)
        return notice.id

    @override
    @transactional
    async def update_notice(self, update_req_vo: NoticeSaveReqVO) -> None:
        await self._validate_mail_channel_permission(update_req_vo)
        self.notification_dispatcher.validate_channels(update_req_vo.channels)
        await self._validate_for_update(update_req_vo.id)
        update_obj = NoticeDO(
            **update_req_vo.to_write_dict(
                fields={
                    "id",
                    "title",
                    "type",
                    "user_type",
                    "channels",
                    "sms_template_code",
                    "mail_account_id",
                    "content",
                    "publisher",
                    "status",
                },
            )
        )
        update_obj.content = self.rich_text_policy.sanitize(update_obj.content)
        await self.notice_mapper.update_by_id(update_obj)

    @override
    @transactional
    async def update_status(self, notice_id: int, status: int) -> None:
        """更新系统通知状态"""
        await self._validate_for_update(notice_id)
        update_obj = NoticeDO(id=notice_id, status=status)
        await self.notice_mapper.update_by_id(update_obj)

    @override
    @transactional
    async def delete_notice(self, id: int) -> None:
        await self._validate_for_update(id)
        await self.notice_mapper.delete_by_id(id)

    @override
    @transactional
    async def delete_notice_batch(self, ids: list[int]) -> int:
        notices = await self.notice_mapper.select_by_ids(ids)
        if len(notices) != len(ids):
            raise ServiceException(ErrorCodeConstants.NOTICE_NOT_FOUND)
        for n in notices:
            if n.code:
                raise ServiceException(ErrorCodeConstants.NOTICE_CAN_NOT_UPDATE_SYSTEM_TYPE)
        return await self.notice_mapper.delete_by_ids(ids)

    @override
    async def get_notice_page(self, req_vo: NoticePageReqVO) -> PageResult[NoticeDO]:
        return await self.notice_mapper.select_page(req_vo)

    @override
    async def get_notice(self, id: int) -> NoticeDO:
        return await self.notice_mapper.select_by_id(id)

    @staticmethod
    def _require_member_recipient_provider() -> MemberRecipientProvider:
        """从当前应用容器解析可选的会员收件人提供者。"""
        provider = ApplicationContext.current().container.get_optional(MemberRecipientProvider)
        if provider is None:
            raise ServiceException(
                GlobalErrorCodeConstants.SERVICE_UNAVAILABLE,
                msg="会员模块未启用，无法推送会员通知",
                message_key="system.notice.member_unavailable",
            )
        return provider

    async def _resolve_recipients(
        self, user_type: int, user_ids: list[int]
    ) -> tuple[list[NotificationRecipient], set[int]]:
        """按通知用户类型解析收件人信息列表，并返回被过滤跳过的禁用收件人编号集合。"""
        if user_type == UserTypeEnum.ADMIN.code:
            users = await self.admin_user_service.get_user_list(user_ids)
            active_admins: list[NotificationRecipient] = []
            disabled_admin_ids: set[int] = set()
            for user in users:
                if user.status != StatusEnum.ENABLE.code:
                    disabled_admin_ids.add(user.id)
                    continue
                active_admins.append(
                    NotificationRecipient(
                        id=user.id,
                        email=user.email,
                        mobile=user.mobile,
                        nickname=user.nickname,
                    )
                )
            return active_admins, disabled_admin_ids
        if user_type == UserTypeEnum.MEMBER.code:
            provider = self._require_member_recipient_provider()
            members = await provider.get_recipients_by_ids(user_ids)
            active_recipients: list[NotificationRecipient] = []
            disabled_member_ids: set[int] = set()
            for member in members:
                if member.status != StatusEnum.ENABLE.code:
                    disabled_member_ids.add(member.id)
                    continue
                active_recipients.append(
                    NotificationRecipient(
                        id=member.id,
                        email=member.email,
                        mobile=member.mobile,
                        nickname=member.nickname,
                    )
                )
            return active_recipients, disabled_member_ids
        raise ServiceException(
            GlobalErrorCodeConstants.BAD_REQUEST,
            msg="当前通知不支持该用户类型",
            message_key="system.notice.unsupported_user_type",
        )

    @override
    async def send_notice(self, req: NoticeSendReqVO) -> NoticeSendRespVO:
        notice_id, user_ids, dept_ids = req.id, req.user_ids, req.dept_ids
        notice = await self.get_notice(notice_id)
        if notice is None:
            raise ServiceException(ErrorCodeConstants.NOTICE_NOT_FOUND)
        if notice.status != StatusEnum.ENABLE.code:
            raise ServiceException(ErrorCodeConstants.NOTICE_NOT_ENABLE)
        if notice.user_type not in (UserTypeEnum.ADMIN.code, UserTypeEnum.MEMBER.code):
            raise ServiceException(
                GlobalErrorCodeConstants.BAD_REQUEST,
                msg="当前通知不支持该用户类型",
                message_key="system.notice.unsupported_user_type",
            )
        if notice.user_type == UserTypeEnum.MEMBER.code:
            if dept_ids:
                raise ServiceException(
                    GlobalErrorCodeConstants.BAD_REQUEST,
                    msg="会员通知不支持按部门推送",
                    message_key="system.notice.member_department",
                )
            self._require_member_recipient_provider()
        self._validate_dispatch_payload(notice)
        unique_user_ids = list(dict.fromkeys(int(uid) for uid in user_ids))
        unique_dept_ids = list(dict.fromkeys(int(dept_id) for dept_id in dept_ids))
        target_user_ids: set[int] = set(unique_user_ids)
        target_dept_names: list[str] | None = None
        if unique_dept_ids:
            dept_name_list: list[str] = []
            all_dept_ids: set[int] = set()
            for dept_id in unique_dept_ids:
                dept = await self.dept_service.get_dept(dept_id)
                if dept is None:
                    raise ServiceException(ErrorCodeConstants.DEPT_NOT_FOUND)
                dept_name_list.append(dept.name)
                child_dept_ids = await self.dept_service.get_child_dept_id_list_from_cache(dept_id)
                all_dept_ids.update(child_dept_ids)
                all_dept_ids.add(dept_id)
            target_dept_names = dept_name_list
            dept_users = await self.admin_user_service.get_user_list_by_dept_ids(list(all_dept_ids))
            target_user_ids.update(user.id for user in dept_users)
        if not target_user_ids:
            raise ServiceException(ErrorCodeConstants.NOTICE_SEND_USER_NOT_EXISTS)
        if len(target_user_ids) > self.MAX_EXPANDED_RECIPIENTS:
            raise IllegalArgumentException(
                msg="单次通知推送展开后收件人不能超过 {} 人",
                message_key="system.notice.expanded_recipient_limit",
                format_args=(self.MAX_EXPANDED_RECIPIENTS,),
            )
        final_user_ids = list(target_user_ids)
        user_info_list, skipped_disabled_ids = await self._resolve_recipients(
            notice.user_type, final_user_ids
        )
        resolved_ids = {user.id for user in user_info_list} | skipped_disabled_ids
        if not resolved_ids or any(uid not in resolved_ids for uid in unique_user_ids):
            raise ServiceException(ErrorCodeConstants.NOTICE_SEND_USER_NOT_EXISTS)
        total_count = len(user_info_list) + len(skipped_disabled_ids)
        has_user = bool(unique_user_ids)
        has_dept = bool(unique_dept_ids)
        if has_user and has_dept:
            push_target_type = NoticePushTargetTypeEnum.MIXED.code
        elif has_dept:
            push_target_type = NoticePushTargetTypeEnum.DEPT.code
        else:
            push_target_type = NoticePushTargetTypeEnum.USER.code
        publisher_info = await NoticeServiceImpl.build_publisher_info(
            self.security, self.admin_user_service
        )
        notice_log_id = await self._create_notice_log(
            notice.user_type,
            NoticeLogCreateBO(
                notice_id=notice_id,
                notice_title=notice.title,
                notice_type=notice.type,
                push_target_type=push_target_type,
                target_user_ids=unique_user_ids if unique_user_ids else None,
                target_dept_ids=unique_dept_ids if unique_dept_ids else None,
                target_dept_names=target_dept_names,
                push_channels=notice.channels,
                total_count=total_count,
                publisher_info=publisher_info,
            ),
        )
        skip_reason = (
            self.DISABLED_MEMBER_SKIP_REASON
            if notice.user_type == UserTypeEnum.MEMBER.code
            else self.DISABLED_ADMIN_SKIP_REASON
        )
        if skipped_disabled_ids:
            logger.info(
                "【NoticeServiceImpl】通知推送跳过收件人, 通知ID: {}, 日志ID: {}, 跳过人数: {}, 跳过原因: {}",
                notice_id,
                notice_log_id,
                len(skipped_disabled_ids),
                skip_reason,
            )
        summary = await self._dispatch_notification(
            notice,
            user_info_list,
            notice_log_id,
            publisher_info,
            skipped_user_ids=skipped_disabled_ids,
            skip_reasons=[skip_reason] if skipped_disabled_ids else [],
            translate=self._translate_channel_reason,
        )
        logger.info(
            f"【NoticeServiceImpl】通知分发完成, 通知ID: {notice_id}, 目标用户: {total_count}, 日志ID: {notice_log_id}"
        )
        return summary

    def _translate_channel_reason(self, reason: str, detail: FieldError | None) -> str:
        if detail is not None and detail.message == reason:
            key, args = detail.message_key, detail.format_args
        else:
            key, args = _CHANNEL_REASON_KEYS.get(reason), ()
        if key is None:
            return reason
        return self.translator.translate_any_scope(
            key, RequestContext.current().accept_language, default=reason, args=args
        )

    async def _dispatch_notification(
        self,
        notice: NoticeDO,
        user_info_list,
        notice_log_id: int,
        publisher_info,
        *,
        skipped_user_ids: set[int],
        skip_reasons: list[str],
        translate: Callable[[str, FieldError | None], str] | None = None,
    ) -> NoticeSendRespVO:
        """等待消息持久化和渠道提交；仅所有收件人在所有渠道均未送达时返回失败。"""
        dispatch_result = await self.notification_dispatcher.send_notification(
            notice,
            user_info_list,
            NotificationDispatchContext(
                notice_log_id=notice_log_id,
                publisher_info=NoticePublisherInfoDTO.from_raw(publisher_info),
                skipped_user_ids=set(skipped_user_ids),
                skip_reasons=list(skip_reasons),
            ),
        )
        if not dispatch_result.delivered_user_ids:
            counts = (
                dispatch_result.unaccepted_fail_count,
                dispatch_result.unknown_count,
                dispatch_result.skipped_count,
            )
            if dispatch_result.unknown_user_ids:
                raise ServiceException(
                    GlobalErrorCodeConstants.SERVICE_UNAVAILABLE,
                    *counts,
                    msg="通知分发结果未知，请先核实发送记录后再决定是否重试，明确失败人数：{}，待核人数：{}，跳过人数：{}",
                    message_key="system.notice.delivery_unknown",
                )
            raise ServiceException(
                GlobalErrorCodeConstants.SERVICE_UNAVAILABLE,
                *counts,
                msg="通知分发失败，明确失败人数：{}，待核人数：{}，跳过人数：{}",
                message_key="system.notice.delivery_failed",
            )
        channel_results: list[NoticeSendChannelRespVO] = []
        for item in dispatch_result.channel_results:
            channel_skip_reasons = list(dict.fromkeys(item.skip_reasons))
            channel_skip_reason_set = set(channel_skip_reasons)
            channel_failure_reasons = list(
                dict.fromkeys(
                    reason
                    for reason in item.failure_reasons
                    if reason not in channel_skip_reason_set
                )
            )
            if translate is not None:
                channel_skip_reasons = [translate(reason, None) for reason in channel_skip_reasons]
                channel_failure_reasons = [
                    translate(reason, item.failure_detail) for reason in channel_failure_reasons
                ]
            channel_results.append(
                NoticeSendChannelRespVO(
                    channel_code=item.channel_code,
                    success_count=item.success_count,
                    final_delivered_count=item.final_delivered_count,
                    skipped_count=item.skipped_count,
                    fail_count=item.fail_count,
                    unknown_count=item.unknown_count,
                    retry_user_ids=sorted(
                        item.failed_user_ids - item.success_user_ids - item.unknown_user_ids
                    ),
                    skip_reasons=channel_skip_reasons,
                    failure_reasons=channel_failure_reasons,
                )
            )
        return NoticeSendRespVO(
            notice_log_id=notice_log_id,
            total_count=dispatch_result.total_count,
            success_count=dispatch_result.success_count,
            skipped_count=dispatch_result.skipped_count,
            fail_count=dispatch_result.fail_count,
            final_delivered_count=dispatch_result.final_delivered_count,
            partial_fail_count=dispatch_result.partial_fail_count,
            partial_skipped_count=dispatch_result.partial_skipped_count,
            unknown_count=dispatch_result.unknown_count,
            channel_results=channel_results,
        )

    @override
    async def send_notice_direct(self, req: NoticeSendDTO) -> int:
        """基于内置通知模板发送动态通知"""
        unique_user_ids = list(dict.fromkeys(int(uid) for uid in req.user_ids))
        if not unique_user_ids:
            raise ServiceException(ErrorCodeConstants.NOTICE_SEND_USER_NOT_EXISTS)
        if len(unique_user_ids) > self.MAX_EXPANDED_RECIPIENTS:
            raise IllegalArgumentException(
                msg="单次通知推送收件人不能超过 {} 人",
                message_key="system.notice.recipient_limit",
                format_args=(self.MAX_EXPANDED_RECIPIENTS,),
            )
        template = await self.notice_mapper.select_by_code(req.notice_code)
        if template is None:
            logger.error(f"【NoticeServiceImpl】未找到内置通知模板, code={req.notice_code}")
            raise ServiceException(ErrorCodeConstants.NOTICE_NOT_FOUND)
        if template.status != StatusEnum.ENABLE.code:
            raise ServiceException(ErrorCodeConstants.NOTICE_SEND_TEMPLATE_DISABLED)
        notice = NoticeDO(
            id=template.id,
            title=req.title,
            content=req.content,
            type=template.type,
            user_type=template.user_type,
            channels=template.channels if req.channels is None else req.channels,
            sms_template_code=template.sms_template_code,
            mail_account_id=template.mail_account_id,
            status=template.status,
        )
        if notice.user_type not in (UserTypeEnum.ADMIN.code, UserTypeEnum.MEMBER.code):
            raise ServiceException(
                GlobalErrorCodeConstants.BAD_REQUEST,
                msg="当前通知不支持该用户类型",
                message_key="system.notice.unsupported_user_type",
            )
        if notice.user_type == UserTypeEnum.MEMBER.code:
            self._require_member_recipient_provider()
        self._validate_dispatch_payload(notice)
        user_info_list, skipped_disabled_ids = await self._resolve_recipients(
            notice.user_type, unique_user_ids
        )
        resolved_ids = {user.id for user in user_info_list} | skipped_disabled_ids
        if len(resolved_ids) != len(unique_user_ids):
            logger.warning(
                f"【NoticeServiceImpl】send_notice_direct: 存在无效收件人, user_ids={unique_user_ids}"
            )
            raise ServiceException(ErrorCodeConstants.NOTICE_SEND_USER_NOT_EXISTS)
        total_count = len(user_info_list) + len(skipped_disabled_ids)
        notice_log_id = await self._create_notice_log(
            notice.user_type,
            NoticeLogCreateBO(
                notice_id=notice.id,
                notice_title=req.title,
                notice_type=notice.type,
                push_target_type=NoticePushTargetTypeEnum.USER.code,
                target_user_ids=unique_user_ids,
                target_dept_ids=None,
                target_dept_names=None,
                push_channels=notice.channels,
                total_count=total_count,
                publisher_info=req.publisher_info,
            ),
        )
        skip_reason = (
            self.DISABLED_MEMBER_SKIP_REASON
            if notice.user_type == UserTypeEnum.MEMBER.code
            else self.DISABLED_ADMIN_SKIP_REASON
        )
        if skipped_disabled_ids:
            logger.info(
                "【NoticeServiceImpl】通知推送跳过收件人, 通知ID: {}, 日志ID: {}, 跳过人数: {}, 跳过原因: {}",
                notice.id,
                notice_log_id,
                len(skipped_disabled_ids),
                skip_reason,
            )
        await self._dispatch_notification(
            notice,
            user_info_list,
            notice_log_id,
            req.publisher_info,
            skipped_user_ids=skipped_disabled_ids,
            skip_reasons=[skip_reason] if skipped_disabled_ids else [],
        )
        logger.info(
            f"【NoticeServiceImpl】动态通知分发完成, 模板: {req.notice_code}, 目标用户: {total_count}"
        )
        return notice.id

    def _validate_dispatch_payload(self, notice: NoticeDO) -> None:
        """在创建推送日志前校验通知正文、已注册渠道及渠道必填依赖，避免残留推送中孤儿日志。"""
        if not isinstance(notice.content, str) or not notice.content.strip():
            raise IllegalArgumentException(
                msg="通知正文不能为空", message_key="system.notice.content_required"
            )
        validated_channels = self.notification_dispatcher.validate_channels(notice.channels)
        if NotificationChannelEnum.SMS.code in validated_channels and (
            not isinstance(notice.sms_template_code, str) or not notice.sms_template_code.strip()
        ):
            raise IllegalArgumentException(
                msg="选择短信渠道时，短信模板编码不能为空",
                message_key="validation.system.notice_sms_template_required",
            )
        if (
            NotificationChannelEnum.MAIL.code in validated_channels
            and notice.mail_account_id is None
        ):
            raise IllegalArgumentException(
                msg="选择邮件渠道时，邮箱账号编号不能为空",
                message_key="validation.system.notice_mail_account_required",
            )

    async def _create_notice_log(self, user_type: int, req: NoticeLogCreateBO) -> int:
        """创建推送日志；会员通知切入受控工作负载执行，管理员通知沿用当前数据权限。"""
        if user_type == UserTypeEnum.MEMBER.code:
            async with self.workloads.scope(self.MEMBER_NOTICE_PUSH_CAPABILITY):
                return await self.notice_log_service.create_notice_log(req)
        return await self.notice_log_service.create_notice_log(req)

    async def _validate_mail_channel_permission(self, req_vo: NoticeSaveReqVO) -> None:
        """非超级管理员不得在通知中使用邮件渠道或指定邮箱账号。"""
        if (
            NotificationChannelEnum.MAIL.code not in req_vo.channels
            and req_vo.mail_account_id is None
        ):
            return
        user_id = int(self.security.require().account_id)
        if not await self.permission_service.has_any_roles(user_id, RoleCodeEnum.SUPER_ADMIN.code):
            raise ServiceException(ErrorCodeConstants.NOTICE_MAIL_CHANNEL_SUPER_ADMIN_ONLY)

    async def _validate_for_update(self, id: int) -> NoticeDO:
        """校验通知是否存在且非内置"""
        notice = await self.notice_mapper.select_by_id(id)
        if notice is None:
            raise ServiceException(ErrorCodeConstants.NOTICE_NOT_FOUND)
        if notice.builtin == BuiltinTypeEnum.BUILTIN.code:
            raise ServiceException(ErrorCodeConstants.NOTICE_CAN_NOT_UPDATE_SYSTEM_TYPE)
        return notice
