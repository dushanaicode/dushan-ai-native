from functools import partial

from loguru import logger

from framework.common.exception import BaseBusinessException
from framework.starter_database.public import SessionProvider
from framework.starter_di.public import Inject, service
from framework.starter_i18n.public import I18nTranslator
from framework.starter_security.public import SecurityService
from framework.starter_web.public import RequestContext
from module_crm.service.bpm.bpm_access_service import COPY, HANDLE, LEDGER, MINE, BpmAccessService
from module_crm.service.bpm.bpm_notice_service import BpmNoticeService
from module_system.api.notification.dto.notice_send_dto import NoticeSendDTO
from module_system.api.notification.notice_api import NoticeApi


@service(interface=BpmNoticeService)
class BpmNoticeServiceImpl(BpmNoticeService):
    database: SessionProvider = Inject()
    security: SecurityService = Inject()
    access: BpmAccessService = Inject()
    notices: NoticeApi = Inject()
    i18n: I18nTranslator = Inject()

    def pending(self, users: list[int]) -> None:
        for uid in users:
            self._register(uid, "bpm_task_pending", HANDLE, None)

    def result(self, starter: int, status: str, copies: list[int]) -> None:
        self._register(starter, "bpm_instance_result", MINE, status)
        for uid in copies:
            if uid != starter:
                self._register(uid, "bpm_result_cc", COPY, None)

    def _register(self, uid: int, code: str, required: tuple[str, ...], status: str | None) -> None:
        self.database.after_commit(
            partial(self._send, self.access.account(), uid, code, required, status),
            required=True,
            name=code,
        )

    async def _send(
        self, actor: int, uid: int, code: str, required: tuple[str, ...], status: str | None
    ) -> None:
        # 每位收件人一个提交后动作。原会话或收件资格变化时不投递。
        try:
            if self.access.account() != actor or not await self.security.has_permissions(*LEDGER):
                logger.warning("bpm.notice.sender_invalid")
                return
            if uid not in await self.access.eligible([uid], required):
                logger.warning("bpm.notice.recipient_ineligible")
                return
            language = RequestContext.current().accept_language
            title = self.i18n.translate(f"crm.bpm.{code}_title", language, scope="crm")
            body = self.i18n.translate(f"crm.bpm.{code}_content", language, scope="crm")
            if status is not None:
                label = self.i18n.translate(
                    f"dict_label.bpm_instance_status.{status}", language, scope="crm"
                )
                body = f"{label} · {body}"
            await self.notices.send_notice_direct(
                NoticeSendDTO(
                    notice_code=code,
                    user_ids=[uid],
                    title=title,
                    content=body,
                    channels=["INTERNAL"],
                    publisher_info=None,
                )
            )
        except (BaseBusinessException, OSError, RuntimeError):
            # 业务已提交，记录受控失败码，不重做审批或记录通知正文。
            logger.warning("bpm.notice.delivery_failed {}", code)
