import hashlib

from loguru import logger

from framework.starter_mq.core.backend_capabilities import BackendCapabilities
from framework.starter_mq.definitions.constants.mq_error_codes import MQErrorCodes
from framework.starter_mq.definitions.enums.exhausted_policy import ExhaustedPolicy
from framework.starter_mq.definitions.enums.message_mode import MessageMode
from framework.starter_mq.definitions.enums.mq_backend import MQBackend
from framework.starter_mq.exception.mq_exception import MQException


class ConsumerRegistry:
    """启动时一次验证声明和覆盖；不从存储里的类名重建可执行对象。"""

    def __init__(self, settings, handlers):
        logger.info("【MQStarter】开始校验消费者声明")
        self.settings = settings
        self.handlers = {}
        self.limits = {}
        self.ignored_overrides = ()
        bindings = set()
        rabbit_queues = set()
        kafka_business_topics = set()
        kafka_internal_topics = set()
        for handler in handlers:
            definition = vars(handler)["__mq_consumer__"]
            if definition.key in self.handlers:
                error = MQException(MQErrorCodes.DECLARATION)
                error.add_note("重复消费者 key: " + definition.key)
                raise error
            self._validate(definition)
            self._reserve_physical_names(
                definition, bindings, rabbit_queues, kafka_business_topics, kafka_internal_topics
            )
            self.handlers[definition.key] = handler
            logger.debug(
                "【MQStarter】消费者={} destination={} group={} mode={} handler={}.{}",
                definition.key,
                definition.destination,
                definition.group,
                definition.mode.value,
                handler.__module__,
                handler.__qualname__,
            )
        if len(self.handlers) > settings.max_consumers:
            raise MQException(MQErrorCodes.DECLARATION)
        logger.info("【MQStarter】消费者声明校验完成：{} 个", len(self.handlers))

    def _reserve_physical_names(
        self, definition, bindings, rabbit_queues, kafka_business_topics, kafka_internal_topics
    ):
        backend = self.settings.backend
        if backend is MQBackend.RABBITMQ:
            names = [
                definition.destination,
                "dlq." + definition.key,
                *(
                    "retry."
                    + hashlib.sha256(definition.key.encode()).hexdigest()[:24]
                    + f".{attempt}"
                    for attempt in range(1, definition.retry.count + 1)
                ),
            ]
            for name in names:
                if name in rabbit_queues:
                    raise MQException(MQErrorCodes.DECLARATION)
                rabbit_queues.add(name)
            return
        if backend is MQBackend.KAFKA:
            topic_id = hashlib.sha256(definition.destination.encode()).hexdigest()[:32]
            retry_id = hashlib.sha256(("retry:" + definition.key).encode()).hexdigest()[:32]
            dlq_id = hashlib.sha256(("dlq:" + definition.key).encode()).hexdigest()[:32]
            binding = (topic_id, definition.group)
            if (
                binding in bindings
                or topic_id in kafka_internal_topics
                or retry_id == dlq_id
                or retry_id in kafka_internal_topics
                or dlq_id in kafka_internal_topics
                or retry_id in kafka_business_topics
                or dlq_id in kafka_business_topics
                or topic_id in {retry_id, dlq_id}
            ):
                raise MQException(MQErrorCodes.DECLARATION)
            bindings.add(binding)
            kafka_business_topics.add(topic_id)
            kafka_internal_topics.update((retry_id, dlq_id))
            return
        binding = (definition.destination, definition.group)
        if definition.mode is not MessageMode.PUBSUB:
            if binding in bindings:
                raise MQException(MQErrorCodes.DECLARATION)
            bindings.add(binding)

    def _validate(self, definition):
        if (
            not isinstance(definition.key, str)
            or not definition.key
            or definition.key != definition.key.strip()
        ):
            raise MQException(MQErrorCodes.DECLARATION)
        try:
            capability = BackendCapabilities.for_mode(self.settings.backend, definition.mode)
            BackendCapabilities.validate_destination(self.settings.backend, definition.destination)
        except ValueError as error:
            raise MQException(MQErrorCodes.DECLARATION, cause=error) from error
        grouped = definition.mode in {MessageMode.STREAM, MessageMode.TOPIC}
        if grouped != bool(definition.group):
            raise MQException(MQErrorCodes.DECLARATION)
        if not capability.acknowledged and (
            definition.retry.count or definition.exhausted is not ExhaustedPolicy.DISCARD
        ):
            raise MQException(MQErrorCodes.DECLARATION)
        if definition.retry.max_delay_seconds > self.settings.max_retry_delay_seconds:
            raise MQException(MQErrorCodes.DECLARATION)
        if definition.session_policy is None and not definition.workload_capabilities:
            raise MQException(MQErrorCodes.DECLARATION)
        if definition.workload_domain is not None and (
            not definition.workload_capabilities
            or not definition.workload_domain
            or definition.workload_domain != definition.workload_domain.strip()
        ):
            raise MQException(MQErrorCodes.DECLARATION)
        if (
            definition.session_policy is not None
            and not definition.session_policy.requires_identity
        ):
            raise MQException(MQErrorCodes.DECLARATION)
        if definition.external_authenticator is not None and not callable(
            getattr(definition.external_authenticator, "authenticate", None)
        ):
            raise MQException(MQErrorCodes.DECLARATION)

    def apply(self, overrides):
        unknown = sorted(set(overrides) - self.handlers.keys())
        if unknown and self.settings.unknown_override == "fail":
            error = MQException(MQErrorCodes.DECLARATION)
            error.add_note("未知消费者覆盖: " + ", ".join(unknown[:16]))
            raise error
        self.ignored_overrides = tuple(unknown)
        if unknown:
            logger.warning(
                "【MQStarter 】忽略未知消费者覆盖，共{}项：{}", len(unknown), unknown[:16]
            )
        for key, handler in self.handlers.items():
            override = overrides.get(key)
            enabled = override is None or override.enabled is not False
            concurrency = self.settings.concurrency
            prefetch = self.settings.prefetch
            if override is not None:
                if override.concurrency is not None:
                    concurrency = override.concurrency
                if override.prefetch is not None:
                    prefetch = override.prefetch
            if (
                not 1 <= concurrency <= self.settings.max_concurrency
                or not concurrency <= prefetch <= self.settings.max_prefetch
            ):
                raise MQException(MQErrorCodes.DECLARATION)
            self.limits[key] = (enabled, concurrency, prefetch)
            logger.debug(
                "【MQStarter】消费者={} enabled={} concurrency={} prefetch={}",
                key,
                enabled,
                concurrency,
                prefetch,
            )
        logger.info(
            "【MQStarter】消费者运行配置已绑定：启用 {} 个，停用 {} 个",
            len(self.active()),
            len(self.handlers) - len(self.active()),
        )

    def active(self):
        return [handler for key, handler in self.handlers.items() if self.limits[key][0]]
