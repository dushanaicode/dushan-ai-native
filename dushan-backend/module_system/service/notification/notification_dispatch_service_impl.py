from collections.abc import Sequence

from loguru import logger

from framework.common.enums import UserTypeEnum
from framework.common.exception import (
    BaseBusinessException,
    ConfigurationException,
    IllegalArgumentException,
)
from framework.starter_database.exception.transaction_outcome import TransactionOutcome
from framework.starter_di.public import (
    Inject,
    post_construct_hook,
    service,
)
from module_system.dal.dataobject.notification.notice_do import NoticeDO
from module_system.definitions.enums.notification.notification_channel_enum import (
    NotificationChannelEnum,
)
from module_system.framework.notification.channel.enqueue_error_classifier import (
    enqueue_error_outcome,
    is_uncertain_enqueue_error,
)
from module_system.framework.notification.channel.notification_channel_handler import (
    NotificationChannelHandler,
)
from module_system.framework.notification.delivery.delivery_definite_failure import (
    DeliveryDefiniteFailure,
)
from module_system.framework.notification.model.notice_publisher_info_dto import (
    NoticePublisherInfoDTO,
)
from module_system.framework.notification.model.notification_channel_result import (
    NotificationChannelResult,
)
from module_system.framework.notification.model.notification_dispatch_context import (
    NotificationDispatchContext,
)
from module_system.framework.notification.model.notification_dispatch_result import (
    NotificationDispatchResult,
)
from module_system.framework.notification.model.notification_recipient import NotificationRecipient
from module_system.service.notification.bo.notice_log_result_bo import NoticeLogResultBO
from module_system.service.notification.bo.notice_message_create_bo import NoticeMessageCreateBO
from module_system.service.notification.notice_log_service import (
    NoticeLogService,
)
from module_system.service.notification.notice_message_service import (
    NoticeMessageService,
)
from module_system.service.notification.notification_dispatch_service import (
    NotificationDispatchService,
)
from module_system.service.workload.system_workload_service import SystemWorkloadService


@service(interface=NotificationDispatchService)
class NotificationDispatchServiceImpl(NotificationDispatchService):
    """
    通知处理器编排器实现（MQ 异步版）

    负责：
    1. 校验渠道处理器无重复注册及通知渠道均已注册
    2. 为所有用户创建站内信记录（notice_message），并关联 notice_log_id
    3. 按渠道调度对应处理器并区分已受理、最终送达、部分失败、跳过与结果未知
    4. 更新推送日志的统计及最终状态
    """

    MEMBER_NOTICE_PUSH_CAPABILITY = "system.notification.member.push"
    MEMBER_NOTICE_LOG_READ_CAPABILITY = "system.notification.member.log.read"
    _INTERNAL_MESSAGE_CREATE_FAILED_REASON = "站内信记录创建失败"
    _INTERNAL_MESSAGE_CREATE_UNKNOWN_REASON = "站内信创建结果未知，请先核实发送记录"
    _INTERNAL_CHANNEL_UNSCHEDULED_FAILED_REASON = "站内信记录创建失败，站内信渠道未调度"
    _INTERNAL_CHANNEL_UNSCHEDULED_UNKNOWN_REASON = (
        "站内信创建结果未知，站内信渠道未调度，请先核实发送记录"
    )

    notice_message_service: NoticeMessageService = Inject()
    notice_log_service: NoticeLogService = Inject()
    notification_channel_handlers: list[NotificationChannelHandler] = Inject()
    workloads: SystemWorkloadService = Inject()

    @post_construct_hook
    def validate_registered_handlers(self) -> None:
        """启动时校验渠道处理器无重复注册，避免静默覆盖。"""
        self._get_handlers()

    def validate_channels(self, channels: Sequence[str] | None) -> list[str]:
        """校验通知渠道非空、不重复且均已注册对应渠道处理器。"""
        return self._validate_channels_with_handlers(channels, self._get_handlers())

    async def send_notification(
        self,
        notice: NoticeDO,
        users: list[NotificationRecipient],
        dispatch_context: NotificationDispatchContext | None = None,
    ) -> NotificationDispatchResult:
        """根据通知中定义的渠道调度对应处理器，按人核算受理、部分失败、跳过、未知与最终送达。"""
        context = NotificationDispatchContext() if dispatch_context is None else dispatch_context
        pre_skipped_user_ids = set(context.skipped_user_ids)
        skip_reasons = list(context.skip_reasons)
        user_ids = {user.id for user in users}
        all_user_ids = user_ids | pre_skipped_user_ids
        handlers = self._get_handlers()
        validated_channels = self._validate_channels_with_handlers(notice.channels, handlers)
        if not all_user_ids:
            return NotificationDispatchResult(total_count=0)
        if not users:
            result = NotificationDispatchResult(
                total_count=len(all_user_ids),
                delivered_user_ids=set(),
                success_user_ids=set(),
                final_delivered_user_ids=set(),
                partial_failed_user_ids=set(),
                partial_skipped_user_ids=set(),
                skipped_user_ids=pre_skipped_user_ids,
                failed_user_ids=set(),
                unknown_user_ids=set(),
                skip_reasons=skip_reasons,
                failure_reasons=[],
            )
            await self._update_notice_log_result_in_scope(
                notice.user_type, context.notice_log_id, result
            )
            return result
        self._validate_notice_content(notice)
        message_failed_user_ids: set[int] = set()
        message_unknown_user_ids: set[int] = set()
        orchestration_failed_user_ids: set[int] = set()
        orchestration_unknown_user_ids: set[int] = set()
        orchestration_failure_reasons: list[str] = []
        channel_results: list[NotificationChannelResult] = []
        notice_message_id_by_user_id: dict[int, int] = {}
        dispatch_users: list[NotificationRecipient] = []
        dispatch_stage_started = False
        has_internal_channel = NotificationChannelEnum.INTERNAL.code in validated_channels
        try:
            if has_internal_channel:
                (
                    notice_message_id_by_user_id,
                    message_failed_user_ids,
                    message_unknown_user_ids,
                ) = await self._create_notice_messages_in_scope(
                    notice, users, context.notice_log_id, context.publisher_info
                )
            dispatch_users = list(users)
            dispatch_stage_started = True
            if dispatch_users:
                await self._dispatch_channels(
                    notice,
                    dispatch_users,
                    notice_message_id_by_user_id,
                    context,
                    channels=validated_channels,
                    handlers=handlers,
                    results=channel_results,
                    message_failed_user_ids=message_failed_user_ids,
                    message_unknown_user_ids=message_unknown_user_ids,
                )
        except DeliveryDefiniteFailure as e:
            undecided_ids = (
                {user.id for user in dispatch_users}
                if dispatch_stage_started
                else (user_ids - message_failed_user_ids - message_unknown_user_ids)
            )
            if is_uncertain_enqueue_error(e):
                orchestration_unknown_user_ids.update(undecided_ids)
                reason = "通知分发结果未知，请先核实发送记录"
            else:
                orchestration_failed_user_ids.update(undecided_ids)
                reason = "通知分发明确拒绝"
            orchestration_failure_reasons.append(reason)
            logger.warning(
                "【通知编排器】{}, 通知ID: {}, 日志ID: {}",
                reason,
                notice.id,
                context.notice_log_id,
            )
        except BaseBusinessException as e:
            logger.warning(
                "【通知编排器】推送编排发生业务异常，保留已受理结果并标记未完成渠道未知, 通知ID: {}, 日志ID: {}, 错误码: {}",
                notice.id,
                context.notice_log_id,
                e.error_code.code,
            )
            undecided_ids = (
                {user.id for user in dispatch_users}
                if dispatch_stage_started
                else (user_ids - message_failed_user_ids - message_unknown_user_ids)
            )
            orchestration_unknown_user_ids.update(undecided_ids)
            orchestration_failure_reasons.append("通知编排发生业务异常，未完成渠道结果未知")
        except Exception as e:
            logger.error(
                "【通知编排器】推送编排发生未预期异常，保留已受理结果并标记未完成渠道未知, 通知ID: {}, 日志ID: {}, 异常类型: {}",
                notice.id,
                context.notice_log_id,
                type(e).__name__,
            )
            undecided_ids = (
                {user.id for user in dispatch_users}
                if dispatch_stage_started
                else (user_ids - message_failed_user_ids - message_unknown_user_ids)
            )
            orchestration_unknown_user_ids.update(undecided_ids)
            orchestration_failure_reasons.append("通知编排发生未预期异常，未完成渠道结果未知")
        (
            delivered_user_ids,
            final_delivered_user_ids,
            channel_failed_ids,
            channel_skipped_ids,
            channel_unknown_ids,
            channel_skip_reasons,
            channel_failure_reasons,
            retry_targets_by_channel,
        ) = self._collect_channel_outcomes(channel_results)
        for reason in channel_skip_reasons:
            if reason not in skip_reasons:
                skip_reasons.append(reason)
        failure_reasons: list[str] = []
        if message_failed_user_ids:
            failure_reasons.append(self._INTERNAL_MESSAGE_CREATE_FAILED_REASON)
        if message_unknown_user_ids:
            failure_reasons.append(self._INTERNAL_MESSAGE_CREATE_UNKNOWN_REASON)
        for reason in (*channel_failure_reasons, *orchestration_failure_reasons):
            if reason not in failure_reasons:
                failure_reasons.append(reason)
        all_failed_ids = (
            message_failed_user_ids | channel_failed_ids | orchestration_failed_user_ids
        ) & all_user_ids
        all_skipped_ids = (pre_skipped_user_ids | channel_skipped_ids) & all_user_ids
        effective_unknown_user_ids = (
            message_unknown_user_ids | channel_unknown_ids | orchestration_unknown_user_ids
        ) & all_user_ids
        effective_delivered_user_ids = delivered_user_ids & user_ids
        effective_success_user_ids = set(effective_delivered_user_ids)
        effective_final_delivered_user_ids = final_delivered_user_ids & effective_delivered_user_ids
        effective_partial_failed_user_ids = effective_delivered_user_ids & (
            all_failed_ids | effective_unknown_user_ids
        )
        effective_failed_user_ids = (
            all_failed_ids - effective_delivered_user_ids
        ) - effective_unknown_user_ids
        effective_partial_skipped_user_ids = effective_delivered_user_ids & all_skipped_ids
        effective_skipped_user_ids = (
            (all_skipped_ids - effective_delivered_user_ids)
            - all_failed_ids
            - effective_unknown_user_ids
        )
        dispatch_result = NotificationDispatchResult(
            total_count=len(all_user_ids),
            delivered_user_ids=effective_delivered_user_ids,
            success_user_ids=effective_success_user_ids,
            final_delivered_user_ids=effective_final_delivered_user_ids,
            partial_failed_user_ids=effective_partial_failed_user_ids,
            partial_skipped_user_ids=effective_partial_skipped_user_ids,
            skipped_user_ids=effective_skipped_user_ids,
            failed_user_ids=effective_failed_user_ids,
            unknown_user_ids=effective_unknown_user_ids,
            skip_reasons=skip_reasons,
            failure_reasons=failure_reasons,
            channel_results=list(channel_results),
            retry_targets_by_channel=retry_targets_by_channel,
        )
        await self._update_notice_log_result_in_scope(
            notice.user_type, context.notice_log_id, dispatch_result
        )
        return dispatch_result

    async def _create_notice_messages_in_scope(
        self,
        notice: NoticeDO,
        users: list[NotificationRecipient],
        notice_log_id: int | None,
        publisher_info: NoticePublisherInfoDTO | None,
    ) -> tuple[dict[int, int], set[int], set[int]]:
        """会员站内信在受控工作负载内创建，管理员站内信沿用当前数据权限。"""
        if notice.user_type == UserTypeEnum.MEMBER.code:
            async with self.workloads.scope(self.MEMBER_NOTICE_PUSH_CAPABILITY):
                return await self._create_notice_messages(
                    notice, users, notice_log_id, publisher_info
                )
        return await self._create_notice_messages(notice, users, notice_log_id, publisher_info)

    async def _update_notice_log_result_in_scope(
        self,
        user_type: int,
        notice_log_id: int | None,
        dispatch_result: NotificationDispatchResult,
    ) -> None:
        """会员推送日志在受控工作负载内回写，管理员推送日志沿用当前上下文。"""
        if notice_log_id is None:
            return
        if user_type == UserTypeEnum.MEMBER.code:
            async with self.workloads.scope(self.MEMBER_NOTICE_PUSH_CAPABILITY):
                await self._update_notice_log_result(notice_log_id, dispatch_result)
            return
        await self._update_notice_log_result(notice_log_id, dispatch_result)

    async def _reconcile_committed_notice_messages(
        self,
        user_type: int,
        notice_log_id: int | None,
        committed_user_ids: list[int],
        notice_message_id_by_user_id: dict[int, int],
        unknown_user_ids: set[int],
    ) -> None:
        """对已提交但抛出后续异常的站内信，按日志、主体域与收件人核对取回编号；无法确认则归入待核。"""
        if notice_log_id is None:
            unknown_user_ids.update(committed_user_ids)
            return

        async def _lookup_all() -> None:
            for user_id in committed_user_ids:
                try:
                    message_id = await self.notice_message_service.find_committed_notice_message_id(
                        notice_log_id, user_type, user_id
                    )
                except BaseBusinessException as e:
                    unknown_user_ids.add(user_id)
                    logger.warning(
                        "【通知编排器】核对用户 {} 已提交站内信失败，归入待核, 日志ID: {}, 错误码: {}",
                        user_id,
                        notice_log_id,
                        e.error_code.code,
                    )
                    continue
                except Exception as e:
                    unknown_user_ids.add(user_id)
                    logger.error(
                        "【通知编排器】核对用户 {} 已提交站内信失败，归入待核, 日志ID: {}, 异常类型: {}",
                        user_id,
                        notice_log_id,
                        type(e).__name__,
                    )
                    continue
                if message_id is None:
                    unknown_user_ids.add(user_id)
                    logger.warning(
                        "【通知编排器】未唯一核对到用户 {} 的已提交站内信，归入待核, 日志ID: {}",
                        user_id,
                        notice_log_id,
                    )
                else:
                    notice_message_id_by_user_id[user_id] = message_id

        if user_type == UserTypeEnum.MEMBER.code:
            try:
                async with self.workloads.scope(self.MEMBER_NOTICE_LOG_READ_CAPABILITY):
                    await _lookup_all()
            except BaseBusinessException as e:
                unknown_user_ids.update(
                    uid for uid in committed_user_ids if uid not in notice_message_id_by_user_id
                )
                logger.warning(
                    "【通知编排器】进入会员站内信核对作用域失败，归入待核, 日志ID: {}, 错误码: {}",
                    notice_log_id,
                    e.error_code.code,
                )
            except Exception as e:
                unknown_user_ids.update(
                    uid for uid in committed_user_ids if uid not in notice_message_id_by_user_id
                )
                logger.error(
                    "【通知编排器】进入会员站内信核对作用域失败，归入待核, 日志ID: {}, 异常类型: {}",
                    notice_log_id,
                    type(e).__name__,
                )
            return
        await _lookup_all()

    async def _create_notice_messages(
        self,
        notice: NoticeDO,
        users: list[NotificationRecipient],
        notice_log_id: int | None,
        publisher_info: NoticePublisherInfoDTO | None,
    ) -> tuple[dict[int, int], set[int], set[int]]:
        """为目标用户批量创建站内信消息记录，并按事务结果区分成功、明确失败与待核。"""
        if not users:
            raise IllegalArgumentException(msg="创建站内信的目标用户不能为空")
        content = self._validate_notice_content(notice)
        logger.debug(
            "【通知编排器】开始为 {} 位用户创建通知记录, 通知ID: {}, 通知日志ID: {}",
            len(users),
            notice.id,
            notice_log_id,
        )
        notice_message_id_by_user_id: dict[int, int] = {}
        failed_user_ids: set[int] = set()
        unknown_user_ids: set[int] = set()
        committed_user_ids: list[int] = []
        sanitized_content = self.notice_message_service.sanitize_notice_content(content)
        for user in users:
            try:
                notice_message_id_by_user_id[
                    user.id
                ] = await self.notice_message_service.create_notice_message(
                    NoticeMessageCreateBO(
                        publisher_info=publisher_info,
                        user_id=user.id,
                        user_type=notice.user_type,
                        notice=notice,
                        sent_channels=[NotificationChannelEnum.INTERNAL.code],
                        notice_log_id=notice_log_id,
                        sanitized_content=sanitized_content,
                    )
                )
            except BaseBusinessException as e:
                outcome = enqueue_error_outcome(e)
                if outcome not in (TransactionOutcome.UNKNOWN, TransactionOutcome.COMMITTED):
                    failed_user_ids.add(user.id)
                    logger.warning(
                        "【通知编排器】为用户 {} 创建通知记录明确失败, 错误码: {}",
                        user.id,
                        e.error_code.code,
                    )
                elif outcome is TransactionOutcome.COMMITTED:
                    committed_user_ids.append(user.id)
                    logger.warning(
                        "【通知编排器】为用户 {} 创建通知记录已提交但后续异常，待核对记录编号, 错误码: {}",
                        user.id,
                        e.error_code.code,
                    )
                else:
                    unknown_user_ids.add(user.id)
                    logger.error(
                        "【通知编排器】为用户 {} 创建通知记录结果未知，归入待核, 错误码: {}",
                        user.id,
                        e.error_code.code,
                    )
            except Exception as e:
                outcome = enqueue_error_outcome(e)
                if outcome not in (TransactionOutcome.UNKNOWN, TransactionOutcome.COMMITTED):
                    failed_user_ids.add(user.id)
                    logger.error(
                        "【通知编排器】为用户 {} 创建通知记录明确失败, 异常类型: {}",
                        user.id,
                        type(e).__name__,
                    )
                elif outcome is TransactionOutcome.COMMITTED:
                    committed_user_ids.append(user.id)
                    logger.warning(
                        "【通知编排器】为用户 {} 创建通知记录已提交但后续异常，待核对记录编号, 异常类型: {}",
                        user.id,
                        type(e).__name__,
                    )
                else:
                    unknown_user_ids.add(user.id)
                    logger.error(
                        "【通知编排器】为用户 {} 创建通知记录结果未知，归入待核, 异常类型: {}",
                        user.id,
                        type(e).__name__,
                    )
        if committed_user_ids:
            await self._reconcile_committed_notice_messages(
                notice.user_type,
                notice_log_id,
                committed_user_ids,
                notice_message_id_by_user_id,
                unknown_user_ids,
            )
        return (notice_message_id_by_user_id, failed_user_ids, unknown_user_ids)

    async def _dispatch_channels(
        self,
        notice: NoticeDO,
        users: list[NotificationRecipient],
        notice_message_id_by_user_id: dict[int, int],
        dispatch_context: NotificationDispatchContext,
        *,
        channels: Sequence[str],
        handlers: dict[str, NotificationChannelHandler],
        results: list[NotificationChannelResult],
        message_failed_user_ids: set[int],
        message_unknown_user_ids: set[int],
    ) -> list[NotificationChannelResult]:
        """按已校验的通知渠道顺序调度对应处理器；依赖站内信编号的渠道对未取得编号的收件人单独标记未调度。"""
        all_target_ids = {user.id for user in users}
        for channel_code in channels:
            handler = handlers[channel_code]
            if channel_code == NotificationChannelEnum.INTERNAL.code:
                eligible_users = [user for user in users if user.id in notice_message_id_by_user_id]
                unscheduled_failed_ids = message_failed_user_ids & all_target_ids
                unscheduled_unknown_ids = message_unknown_user_ids & all_target_ids
                if eligible_users:
                    channel_result = await self._send_channel(
                        handler,
                        notice,
                        eligible_users,
                        notice_message_id_by_user_id,
                        dispatch_context,
                    )
                else:
                    channel_result = NotificationChannelResult(channel_code=channel_code)
                if unscheduled_failed_ids or unscheduled_unknown_ids:
                    merged_reasons = list(channel_result.failure_reasons)
                    if (
                        unscheduled_failed_ids
                        and self._INTERNAL_CHANNEL_UNSCHEDULED_FAILED_REASON not in merged_reasons
                    ):
                        merged_reasons.append(self._INTERNAL_CHANNEL_UNSCHEDULED_FAILED_REASON)
                    if (
                        unscheduled_unknown_ids
                        and self._INTERNAL_CHANNEL_UNSCHEDULED_UNKNOWN_REASON not in merged_reasons
                    ):
                        merged_reasons.append(self._INTERNAL_CHANNEL_UNSCHEDULED_UNKNOWN_REASON)
                    channel_result = channel_result.model_copy(
                        update={
                            "failed_user_ids": set(channel_result.failed_user_ids)
                            | unscheduled_failed_ids,
                            "unknown_user_ids": set(channel_result.unknown_user_ids)
                            | unscheduled_unknown_ids,
                            "failure_reasons": merged_reasons,
                        }
                    )
                results.append(channel_result)
                continue
            results.append(
                await self._send_channel(
                    handler, notice, users, notice_message_id_by_user_id, dispatch_context
                )
            )
        return results

    async def _send_channel(
        self,
        handler: NotificationChannelHandler,
        notice: NoticeDO,
        users: list[NotificationRecipient],
        notice_message_id_by_user_id: dict[int, int],
        dispatch_context: NotificationDispatchContext,
    ) -> NotificationChannelResult:
        """执行单个通知渠道处理器；仅明确前置拒绝记为失败，其余逃逸异常记为结果未知。"""
        try:
            return await handler.send(notice, users, notice_message_id_by_user_id, dispatch_context)
        except DeliveryDefiniteFailure as e:
            if is_uncertain_enqueue_error(e):
                return NotificationChannelResult.unknown(
                    handler.channel_type.code, [user.id for user in users], "渠道处理器执行结果未知"
                )
            logger.warning("【通知编排器】执行渠道 '{}' 处理器前置拒绝", handler.channel_type.code)
            return NotificationChannelResult.failed(
                handler.channel_type.code, [user.id for user in users], "渠道前置校验拒绝"
            )
        except BaseBusinessException as e:
            logger.warning(
                "【通知编排器】执行渠道 '{}' 处理器结果未知, 错误码: {}",
                handler.channel_type.code,
                e.error_code.code,
            )
            return NotificationChannelResult.unknown(
                handler.channel_type.code, [user.id for user in users], "渠道处理器执行结果未知"
            )
        except Exception as e:
            logger.error(
                "【通知编排器】执行渠道 '{}' 处理器结果未知, 异常类型: {}",
                handler.channel_type.code,
                type(e).__name__,
            )
            return NotificationChannelResult.unknown(
                handler.channel_type.code, [user.id for user in users], "渠道处理器执行结果未知"
            )

    def _get_handlers(self) -> dict[str, NotificationChannelHandler]:
        """返回通知渠道与处理器的映射关系，重复注册直接报配置错误。"""
        handlers: dict[str, NotificationChannelHandler] = {}
        for handler in self.notification_channel_handlers:
            code = handler.channel_type.code
            if code in handlers:
                raise ConfigurationException(msg=f"通知渠道处理器重复注册：{code}")
            handlers[code] = handler
        return handlers

    @staticmethod
    def _validate_channels_with_handlers(
        channels: Sequence[str] | None,
        handlers: dict[str, NotificationChannelHandler],
    ) -> list[str]:
        if not channels:
            raise IllegalArgumentException(
                msg="通知渠道不能为空", message_key="validation.system.notice_channels_required"
            )
        seen: set[str] = set()
        validated: list[str] = []
        for channel_code in channels:
            if not isinstance(channel_code, str) or not channel_code.strip():
                raise IllegalArgumentException(
                    msg="通知渠道编码不能为空", message_key="system.notice.channel_code_required"
                )
            if channel_code in seen:
                raise IllegalArgumentException(
                    msg="通知渠道重复：{}",
                    message_key="system.notice.duplicate_channel",
                    format_args=(channel_code,),
                )
            if channel_code not in handlers:
                raise IllegalArgumentException(
                    msg="通知渠道处理器未注册：{}",
                    message_key="system.notice.channel_unavailable",
                    format_args=(channel_code,),
                )
            seen.add(channel_code)
            validated.append(channel_code)
        return validated

    @staticmethod
    def _validate_notice_content(notice: NoticeDO) -> str:
        if not isinstance(notice.content, str) or not notice.content.strip():
            raise IllegalArgumentException(
                msg="通知正文不能为空", message_key="system.notice.content_required"
            )
        return notice.content

    @staticmethod
    def _collect_channel_outcomes(
        channel_results: list[NotificationChannelResult],
    ) -> tuple[
        set[int],
        set[int],
        set[int],
        set[int],
        set[int],
        list[str],
        list[str],
        dict[str, set[int]],
    ]:
        """分别汇总各渠道已受理、最终送达、失败、跳过、未知用户与可重试目标。"""
        delivered_user_ids: set[int] = set()
        final_delivered_user_ids: set[int] = set()
        failed_user_ids: set[int] = set()
        skipped_user_ids: set[int] = set()
        unknown_user_ids: set[int] = set()
        skip_reasons: list[str] = []
        failure_reasons: list[str] = []
        retry_targets_by_channel: dict[str, set[int]] = {}
        for result in channel_results:
            delivered_user_ids.update(result.success_user_ids)
            final_delivered_user_ids.update(result.final_delivered_user_ids)
            failed_user_ids.update(result.failed_user_ids)
            skipped_user_ids.update(result.skipped_user_ids)
            unknown_user_ids.update(result.unknown_user_ids)
            skip_reason_set = set(result.skip_reasons)
            for reason in result.skip_reasons:
                if reason not in skip_reasons:
                    skip_reasons.append(reason)
            for reason in result.failure_reasons:
                if reason in skip_reason_set:
                    continue
                if reason not in failure_reasons:
                    failure_reasons.append(reason)
            retry_targets = (
                result.failed_user_ids - result.success_user_ids - result.unknown_user_ids
            )
            if retry_targets:
                retry_targets_by_channel[result.channel_code] = set(retry_targets)
        return (
            delivered_user_ids,
            final_delivered_user_ids,
            failed_user_ids,
            skipped_user_ids,
            unknown_user_ids,
            skip_reasons,
            failure_reasons,
            retry_targets_by_channel,
        )

    async def _update_notice_log_result(
        self, notice_log_id: int | None, dispatch_result: NotificationDispatchResult
    ) -> None:
        """回写通知日志的受理、失败、部分失败、跳过、未知与最终送达统计。"""
        if notice_log_id is None:
            return
        try:
            await self.notice_log_service.update_notice_log_result(
                NoticeLogResultBO(
                    notice_log_id=notice_log_id,
                    success_count=dispatch_result.success_count,
                    fail_count=dispatch_result.fail_count,
                    delivered_count=len(dispatch_result.delivered_user_ids),
                    partial_fail_count=dispatch_result.partial_fail_count,
                    skipped_count=dispatch_result.skipped_count,
                    partial_skipped_count=dispatch_result.partial_skipped_count,
                    unknown_count=dispatch_result.unknown_count,
                    final_delivered_count=dispatch_result.final_delivered_count,
                )
            )
        except Exception:
            logger.error("通知日志结果写入失败: {}", notice_log_id)
            raise
