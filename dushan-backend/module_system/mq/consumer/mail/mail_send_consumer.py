from framework.starter_di.public import (
    Inject,
)
from framework.starter_mq.public import (
    ConsumerDefinition,
    ExhaustedPolicy,
    MessageHandler,
    MessageMode,
    RetryPolicy,
    consumer,
)
from framework.starter_security.public import SecurityRealm
from framework.starter_web.public import (
    RoutePolicy,
)
from module_system.mq.message.mail.mail_send_message import MailSendMessage
from module_system.service.mail.mail_send_service import MailSendService


@consumer(
    ConsumerDefinition(
        key="system.mail.send",
        destination=MailSendMessage.stream_key,
        mode=MessageMode.STREAM,
        message=MailSendMessage,
        group="mail-consumers",
        retry=RetryPolicy(count=3, delay_seconds=1, backoff=2, max_delay_seconds=30),
        exhausted=ExhaustedPolicy.DEAD_LETTER,
        session_policy=RoutePolicy(realm=SecurityRealm.ACCOUNT),
        workload_capabilities=frozenset({"system.mail.send"}),
    )
)
class MailSendConsumer(MessageHandler):
    mail_send_service: MailSendService = Inject()

    async def handle(self, message: MailSendMessage, context) -> None:
        await self.mail_send_service.do_send_mail(message)
