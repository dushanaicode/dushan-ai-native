import asyncio
import time

from loguru import logger
from pydantic import ValidationError

from framework.common.utils.asyncio_utils import AsyncioUtils
from framework.common.utils.cleanup_utils import CleanupUtils
from framework.starter_cache.exception.redis_recovery import RedisRecovery
from framework.starter_mq.core.consumer_invoker import ConsumerInvoker
from framework.starter_mq.definitions.constants.mq_error_codes import MQErrorCodes
from framework.starter_mq.definitions.enums.message_mode import MessageMode
from framework.starter_mq.definitions.enums.message_state import MessageState
from framework.starter_mq.exception.mq_exception import MQException
from framework.starter_mq.model.consume_outcome import ConsumeOutcome
from framework.starter_mq.model.consume_record import ConsumeRecord
from framework.starter_mq.model.message_context import MessageContext
from framework.starter_security.definitions.constants.security_error_codes import SecurityErrorCodes
from framework.starter_security.exception.security_exception import SecurityException


class ConsumerRunner:
    """保存业务终态后结算传输，结算重试不会再次调用业务。"""

    def __init__(self, runtime):
        self.runtime = runtime
        self.invoker = ConsumerInvoker(runtime)

    async def authenticate(self, definition, delivery):
        runtime = self.runtime
        if definition.external_authenticator is not None and not delivery.retry:

            async def external():
                provider = runtime.application.container.get(definition.external_authenticator)
                result = await provider.authenticate(
                    delivery.body, destination=definition.destination
                )
                runtime.codec.validate(result, definition.destination, check_age=False)
                return runtime.codec.sign(result)

            envelope = await runtime.call(runtime.application.tasks.run_isolated(external))
        else:
            envelope = runtime.codec.decode(delivery.body, definition.destination, check_age=False)
        if (envelope.attempt == 0 and envelope.consumer_key is not None) or (
            envelope.attempt > 0 and envelope.consumer_key != definition.key
        ):
            raise MQException(MQErrorCodes.AUTHENTICATION)
        return envelope

    async def run(self, handler_type, delivery):
        runtime = self.runtime
        definition = handler_type.__mq_consumer__
        started = time.monotonic()
        try:
            envelope = await self.authenticate(definition, delivery)
        except asyncio.CancelledError:
            await AsyncioUtils.run_cancellation_shielded(
                runtime.call(delivery.release()), propagate_cancellation=False
            )
            raise
        except Exception as error:
            rejected = (
                isinstance(error, ValidationError)
                or (
                    isinstance(error, MQException)
                    and error.error_code
                    in {MQErrorCodes.INVALID, MQErrorCodes.AUTHENTICATION, MQErrorCodes.EXPIRED}
                )
                or (
                    isinstance(error, SecurityException)
                    and error.error_code
                    not in {
                        SecurityErrorCodes.UNAVAILABLE,
                        SecurityErrorCodes.CONFIGURATION,
                        SecurityErrorCodes.CLOSED,
                    }
                )
            )
            if not rejected:
                raise
            runtime.rejected += 1
            logger.warning(
                "MQ 消息认证拒绝 key={} error_type={}", definition.key, type(error).__name__
            )
            await runtime.call(delivery.acknowledge())
            return "settled"
        context = MessageContext(
            envelope.message_id,
            definition.key,
            definition.destination,
            envelope.attempt,
        )
        if envelope.ready_at > time.time():
            await runtime.call(delivery.release())
            return "busy"
        instance = runtime.instance if definition.mode is MessageMode.PUBSUB else None
        key = runtime.replay.key(definition, envelope, instance=instance)
        lock = runtime.replay.lock(key)
        try:
            acquired = await lock.acquire()
        except asyncio.CancelledError:
            await AsyncioUtils.run_cancellation_shielded(
                runtime.call(delivery.release()), propagate_cancellation=False
            )
            raise
        if not acquired:
            await runtime.call(delivery.release())
            return "busy"
        lease_lost = asyncio.Event()
        heartbeat = asyncio.create_task(self._renew(lock, lease_lost))
        outcome = None
        observation_errors = []
        pending_signal = None
        wrote_executing = False
        business_entered = False
        digest = None
        result = "settled"

        async def run_shielded(awaitable, operation):
            nonlocal pending_signal
            box = {}

            async def capture():
                box["value"] = await awaitable

            error, cancellation = await CleanupUtils.run_cancellation_safe_cleanup(
                capture, operation
            )
            if cancellation is not None and pending_signal is None:
                pending_signal = cancellation
            if error is not None:
                raise error
            return box["value"]

        try:
            record = await runtime.call(runtime.replay.read(key))
            digest = runtime.codec.digest(envelope)
            if record is not None and record["digest"] != digest:
                raise MQException(MQErrorCodes.CONFLICT)
            if record is not None and (
                record["stage"] == "done" or envelope.attempt < record["attempt"]
            ):
                await run_shielded(
                    runtime.call(delivery.acknowledge()), f"mq-dup-ack:{context.message_id}"
                )
                runtime.duplicates += 1
                result = "settled"
            elif record is not None and envelope.attempt > record["attempt"]:
                raise MQException(MQErrorCodes.CONFLICT)
            elif record is not None and record["stage"] == "settle":
                result = await run_shielded(
                    self._settle(definition, envelope, delivery, key, lock, record),
                    f"mq-settle:{context.message_id}",
                )
            else:
                if (record is not None and record["stage"] == "executing") or (
                    record is None and envelope.attempt
                ):
                    outcome = ConsumeOutcome(
                        MessageState.UNKNOWN, MQException(MQErrorCodes.UNKNOWN)
                    )
                elif envelope.expires_at < time.time() - runtime.settings.clock_skew_seconds:
                    outcome = ConsumeOutcome(
                        MessageState.REJECTED, MQException(MQErrorCodes.EXPIRED)
                    )
                else:
                    record = {"digest": digest, "stage": "executing", "attempt": envelope.attempt}
                    await runtime.call(runtime.replay.write(key, lock, record))
                    wrote_executing = True
                    (
                        outcome,
                        pending_signal,
                        business_entered,
                    ) = await self.invoker._invoke_with_signal(
                        handler_type, envelope, context, lease_lost, lock
                    )
                observation_errors.extend(outcome.observation_errors)
                if outcome.state is MessageState.CANCELLED and not business_entered:
                    await run_shielded(
                        self._revert_ready_and_release(
                            key, lock, digest, envelope.attempt, delivery
                        ),
                        f"mq-revert:{context.message_id}",
                    )
                    result = "settled"
                else:
                    if outcome.state is MessageState.CANCELLED:
                        outcome = ConsumeOutcome(
                            MessageState.UNKNOWN, outcome.error, outcome.observation_errors
                        )
                    record = self._terminal(definition, envelope, digest, outcome)
                    await run_shielded(
                        runtime.call(runtime.replay.write(key, lock, record)),
                        f"mq-write:{context.message_id}",
                    )
                    result = await run_shielded(
                        self._settle(definition, envelope, delivery, key, lock, record),
                        f"mq-settle:{context.message_id}",
                    )
        except asyncio.CancelledError:
            await AsyncioUtils.run_cancellation_shielded(
                delivery.release(), propagate_cancellation=False
            )
            raise
        except Exception as error:
            observation_errors.append(error)
            if wrote_executing and not business_entered:
                try:
                    await run_shielded(
                        runtime.call(
                            runtime.replay.write(
                                key,
                                lock,
                                {"digest": digest, "stage": "ready", "attempt": envelope.attempt},
                            )
                        ),
                        f"mq-revert:{context.message_id}",
                    )
                except Exception as revert_error:
                    observation_errors.append(revert_error)
            logger.error("MQ 结算停止 key={} error_type={}", definition.key, type(error).__name__)
            # 暂时故障恢复后按 executing/settle/done 记录续接，不重新调用已执行业务。
            await run_shielded(runtime.call(delivery.release()), f"mq-release:{context.message_id}")
            result = "busy" if RedisRecovery.retryable(error) else "halt"
        finally:
            heartbeat.cancel()
            await run_shielded(
                asyncio.gather(heartbeat, return_exceptions=True),
                f"mq-heartbeat:{context.message_id}",
            )
            if lock.release_required:
                try:
                    await run_shielded(lock.release(), f"mq-lock:{context.message_id}")
                except Exception as error:
                    observation_errors.append(error)
            if outcome is not None:
                await run_shielded(
                    self._record(
                        ConsumeRecord(
                            context,
                            outcome.state,
                            time.monotonic() - started,
                            type(outcome.error).__name__ if outcome.error is not None else None,
                            tuple(type(error).__name__ for error in observation_errors),
                        )
                    ),
                    f"mq-record:{context.message_id}",
                )
            elif observation_errors:
                runtime.observation_failures += len(observation_errors)
        if pending_signal is not None:
            raise pending_signal
        return result

    async def _revert_ready_and_release(self, key, lock, digest, attempt, delivery):
        await self.runtime.call(
            self.runtime.replay.write(
                key, lock, {"digest": digest, "stage": "ready", "attempt": attempt}
            )
        )
        await self.runtime.call(delivery.release())

    def _terminal(self, definition, envelope, digest, outcome):
        state = outcome.state
        error_type = type(outcome.error).__name__ if outcome.error is not None else None
        if state is MessageState.RETRY and envelope.attempt < definition.retry.count:
            delay = definition.retry.delay(envelope.attempt + 1)
            ready = time.time() + delay
            if ready < envelope.expires_at:
                return {
                    "digest": digest,
                    "stage": "settle",
                    "attempt": envelope.attempt,
                    "action": "retry",
                    "ready_at": ready,
                    "state": state.value,
                    "error_type": error_type,
                }
        action = "ack" if state is MessageState.SUCCEEDED else definition.exhausted.value
        return {
            "digest": digest,
            "stage": "settle",
            "attempt": envelope.attempt,
            "action": action,
            "state": state.value,
            "error_type": error_type,
        }

    async def _settle(self, definition, envelope, delivery, key, lock, record):
        runtime = self.runtime
        action = record["action"]
        if action == "hold":
            logger.error("MQ 消息保留未确认 key={} state={}", definition.key, record["state"])
            return "halt"
        if action == "retry":
            retry = runtime.codec.sign(
                envelope.model_copy(
                    update={
                        "attempt": envelope.attempt + 1,
                        "ready_at": record["ready_at"],
                        "consumer_key": definition.key,
                    }
                )
            )
            await runtime.call(
                runtime.backend.retry(definition, retry, runtime.codec.encode(retry))
            )
            saved = {"digest": record["digest"], "stage": "ready", "attempt": retry.attempt}
        else:
            if action == "dead_letter":
                body = runtime.codec.canonical(
                    {
                        "consumer_key": definition.key,
                        "message_id": envelope.message_id,
                        "state": record["state"],
                        "attempt": envelope.attempt,
                        "error_type": record["error_type"],
                        "replayable": record["state"] != MessageState.UNKNOWN.value,
                        "envelope": None
                        if record["state"] == MessageState.UNKNOWN.value
                        else envelope.model_dump(),
                    }
                )
                await runtime.call(runtime.backend.dead_letter(definition, body))
            elif action == "discard":
                logger.warning(
                    "MQ 消息已按声明丢弃 key={} state={}", definition.key, record["state"]
                )
            saved = {"digest": record["digest"], "stage": "done", "attempt": envelope.attempt}
        await runtime.call(runtime.replay.write(key, lock, saved))
        await runtime.call(delivery.acknowledge())
        return "settled"

    async def _renew(self, lock, lease_lost):
        try:
            while True:
                await asyncio.sleep(self.runtime.settings.renew_seconds)
                if not await lock.renew():
                    lease_lost.set()
                    return
        except asyncio.CancelledError:
            raise
        except Exception as error:
            logger.error("MQ 消费续租失败 error_type={}", type(error).__name__)
            lease_lost.set()

    async def _record(self, record):
        runtime = self.runtime
        runtime.completed += 1
        runtime.observation_failures += len(record.observation_error_types)
        if runtime.records is not None:
            try:
                await runtime.call(
                    runtime.application.tasks.run_isolated(lambda: runtime.records.append(record))
                )
            except Exception as error:
                runtime.observation_failures += 1
                logger.error("MQ 消费观测失败 error_type={}", type(error).__name__)
