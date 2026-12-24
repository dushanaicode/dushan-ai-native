from dataclasses import dataclass

from framework.starter_mq.definitions.enums.message_mode import MessageMode
from framework.starter_mq.definitions.enums.mq_backend import MQBackend


@dataclass(frozen=True, slots=True)
class BackendCapabilities:
    acknowledged: bool

    @classmethod
    def for_mode(cls, backend, mode):
        supported = {
            MQBackend.REDIS: {MessageMode.STREAM, MessageMode.PUBSUB},
            MQBackend.RABBITMQ: {MessageMode.QUEUE},
            MQBackend.KAFKA: {MessageMode.TOPIC},
        }[backend]
        if mode not in supported:
            raise ValueError("后端不支持该目的地模式")
        return cls(mode is not MessageMode.PUBSUB)

    @classmethod
    def validate_destination(cls, backend, destination: str) -> None:
        if (
            not isinstance(destination, str)
            or not 1 <= len(destination) <= 128
            or destination != destination.strip()
        ):
            raise ValueError("消息目的地必须为 1-128 字符的非空字符串")
        if backend is MQBackend.RABBITMQ and destination.startswith(("dlq.", "retry.")):
            raise ValueError("RabbitMQ 目的地不能使用保留的内部队列前缀")
        if backend is MQBackend.KAFKA and destination.startswith(("dlq:", "retry:")):
            raise ValueError("Kafka 目的地不能使用保留的内部主题前缀")
