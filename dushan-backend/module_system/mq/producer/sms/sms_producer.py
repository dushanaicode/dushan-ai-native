from framework.starter_database.public import (
    transactional,
)
from framework.starter_di.public import (
    Inject,
    service,
)
from framework.starter_mq.public import (
    MessageMode,
    MQService,
    PublishCommand,
)
from framework.starter_security.public import SecurityService
from module_system.mq.message.sms.sms_send_message import SmsSendMessage
from module_system.mq.producer.sms.sms_producer_protocol import SmsProducerProtocol


@service(interface=SmsProducerProtocol)
class SmsProducer(SmsProducerProtocol):
    mq_service: MQService = Inject()
    security: SecurityService = Inject()

    @transactional
    async def send_sms_message(self, message: SmsSendMessage) -> None:
        """在事务提交后发布短信消息，由框架选择可信身份。"""
        command = PublishCommand(
            destination=SmsSendMessage.stream_key,
            mode=MessageMode.STREAM,
            message=message,
            message_id=message.message_id,
            workload_capability="system.sms.send",
        )
        workload = self.security.context.current_workload()
        if workload is not None and "system.sms.send" not in workload.capabilities:
            async with self.security.authorized_workload(
                workload.audience,
                capability="system.sms.send",
                domain=workload.domain,
            ):
                await self.mq_service.publish_after_commit(command)
            return
        await self.mq_service.publish_after_commit(command)

    @transactional
    async def send_sms_batch(self, sms_batch: list[SmsSendMessage]) -> None:
        for message in sms_batch:
            await self.send_sms_message(message)
