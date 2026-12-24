from __future__ import annotations

from typing import Any, Protocol, runtime_checkable

from module_system.mq.message.mail.mail_send_message import MailSendMessage
from module_system.service.mail.bo.mail_batch_dispatch_bo import MailBatchDispatchBO
from module_system.service.mail.bo.mail_batch_send_bo import MailBatchSendBO
from module_system.service.mail.bo.mail_dispatch_bo import MailDispatchBO
from module_system.service.mail.bo.mail_send_bo import MailSendBO
from module_system.service.mail.bo.prepared_mail_dispatch_bo import PreparedMailDispatchBO


@runtime_checkable
class MailSendService(Protocol):
    async def send_single_mail_to_admin(self, req: MailSendBO) -> int: ...

    async def send_single_mail_to_member(self, req: MailSendBO) -> int: ...

    async def send_multiple_mail_to_admin(self, req: MailBatchSendBO) -> int: ...

    async def send_multiple_mail_to_member(self, req: MailBatchSendBO) -> int: ...

    async def send_single_mail(self, req: MailDispatchBO) -> int: ...

    async def send_multiple_mail(self, req: MailBatchDispatchBO) -> int: ...

    async def prepare_mail_from_account(
        self,
        template_code: str,
        account_id: int | None,
        template_params: dict[str, Any],
    ) -> PreparedMailDispatchBO:
        """预校验邮件模板与发件账号并渲染、净化正文，供批量推送复用。"""
        ...

    async def send_prepared_multiple_mail(
        self, req: MailBatchDispatchBO, prepared: PreparedMailDispatchBO
    ) -> int:
        """复用已准备好的模板、账号与净化正文发送邮件并记录日志。"""
        ...

    async def send_multiple_mail_from_account(
        self, req: MailBatchDispatchBO, account_id: int | None
    ) -> int:
        """从明确选择的账号发送；缺少账号或模板禁用时拒绝，不使用模板账号兜底。"""
        ...

    async def do_send_mail(self, message: MailSendMessage) -> None: ...
