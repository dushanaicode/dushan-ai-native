from framework.common.enums import UserTypeEnum
from module_system.api.user.dto.admin_user_resp_dto import AdminUserRespDTO
from module_system.controller.admin.notification.vo.notice_log.notice_log_detail_resp_vo import (
    NoticeLogDetailRespVO,
)
from module_system.controller.admin.notification.vo.notice_log.notice_log_message_vo import (
    NoticeLogMessageVO,
)
from module_system.dal.dataobject.notification.notice_log_do import NoticeLogDO
from module_system.dal.dataobject.notification.notice_message_do import NoticeMessageDO
from module_system.spi.member.dto.member_recipient_dto import MemberRecipientDTO


class NoticeLogConvert:
    """通知日志转换器"""

    @staticmethod
    def convert_detail(
        notice_log: NoticeLogDO,
        messages: list[NoticeMessageDO],
        user_map: dict[int, AdminUserRespDTO],
        member_map: dict[int, MemberRecipientDTO],
    ) -> NoticeLogDetailRespVO:
        """将 NoticeLogDO、消息列表与管理员/会员映射组装为 NoticeLogDetailRespVO。"""
        detail = NoticeLogDetailRespVO.model_validate(notice_log)
        detail.messages = [
            NoticeLogConvert._convert_message(
                msg, NoticeLogConvert._resolve_recipient(msg, user_map, member_map)
            )
            for msg in messages
        ]
        return detail

    @staticmethod
    def _resolve_recipient(
        msg: NoticeMessageDO,
        user_map: dict[int, AdminUserRespDTO],
        member_map: dict[int, MemberRecipientDTO],
    ) -> AdminUserRespDTO | MemberRecipientDTO | None:
        """按消息用户类型从对应映射中解析收件人。"""
        if msg.user_type == UserTypeEnum.ADMIN.code:
            return user_map.get(msg.user_id)
        if msg.user_type == UserTypeEnum.MEMBER.code:
            return member_map.get(msg.user_id)
        return None

    @staticmethod
    def _convert_message(
        msg: NoticeMessageDO, user: AdminUserRespDTO | MemberRecipientDTO | None
    ) -> NoticeLogMessageVO:
        """将单条 NoticeMessageDO 转换为 NoticeLogMessageVO，并填充用户信息。"""
        msg_vo = NoticeLogMessageVO.model_validate(msg)
        if user is not None:
            msg_vo.username = user.username
            msg_vo.nickname = user.nickname
        return msg_vo
