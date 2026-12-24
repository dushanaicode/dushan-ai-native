import asyncio

from opentelemetry.trace import SpanKind, Status, StatusCode
from pydantic import ValidationError

from framework.common.utils.cleanup_utils import CleanupUtils
from framework.starter_cache.exception.redis_recovery import RedisRecovery
from framework.starter_database.exception.after_commit_exception import AfterCommitException
from framework.starter_database.exception.database_error_translator import DatabaseErrorTranslator
from framework.starter_database.exception.database_exception import DatabaseException
from framework.starter_database.exception.transaction_outcome import TransactionOutcome
from framework.starter_mq.definitions.constants.mq_error_codes import MQErrorCodes
from framework.starter_mq.definitions.enums.message_state import MessageState
from framework.starter_mq.exception.message_not_accepted import MessageNotAccepted
from framework.starter_mq.exception.message_rejected import MessageRejected
from framework.starter_mq.exception.message_result_unknown import MessageResultUnknown
from framework.starter_mq.exception.mq_exception import MQException
from framework.starter_mq.model.consume_outcome import ConsumeOutcome
from framework.starter_security.definitions.constants.security_error_codes import SecurityErrorCodes
from framework.starter_security.exception.security_exception import SecurityException


def _is_control_signal(error: BaseException) -> bool:
    if isinstance(error, asyncio.CancelledError):
        return True
    if isinstance(error, BaseExceptionGroup):
        return any(_is_control_signal(item) for item in error.exceptions)
    return DatabaseErrorTranslator.contains_exit_signal(error)


def _should_record_signal(error: BaseException, state_box: dict) -> bool:
    if DatabaseErrorTranslator.contains_exit_signal(error):
        return True
    return not state_box["internal_cancel"] and _is_control_signal(error)


_DEFINITE_MQ_REJECTION_CODES = frozenset(
    {
        MQErrorCodes.CONFIGURATION,
        MQErrorCodes.CLOSED,
        MQErrorCodes.CAPACITY,
        MQErrorCodes.DECLARATION,
        MQErrorCodes.INVALID,
        MQErrorCodes.AUTHENTICATION,
        MQErrorCodes.CONFLICT,
    }
)
_DEFINITE_UNCOMMITTED_DB_OUTCOMES = frozenset(
    {
        TransactionOutcome.NOT_EXECUTED,
        TransactionOutcome.ROLLED_BACK,
    }
)
_STATE_PRECEDENCE = {
    MessageState.SUCCEEDED: 0,
    MessageState.CANCELLED: 0,
    MessageState.RETRY: 1,
    MessageState.REJECTED: 2,
    MessageState.UNKNOWN: 3,
}
_SETTLEMENT_EXCEPTIONS = (
    BaseExceptionGroup,
    DatabaseException,
    MQException,
    MessageNotAccepted,
    MessageRejected,
    MessageResultUnknown,
    ValidationError,
    TimeoutError,
    ConnectionError,
)


def _iter_exceptions(error: BaseException):
    # 根异常和组成员分别判定。显式包装沿 cause 查找结果，诊断链只用于排除矛盾。
    visited: set[tuple[int, bool]] = set()
    stack = [(error, True)]
    while stack:
        current, branch = stack.pop()
        key = (id(current), branch)
        if key in visited:
            continue
        visited.add(key)
        wrappers: set[int] = set()
        while True:
            cause = current.__cause__
            if current.__context__ is not None and current.__context__ is not cause:
                stack.append((current.__context__, False))
            if cause is None:
                break
            if not branch or isinstance(current, _SETTLEMENT_EXCEPTIONS) or id(current) in wrappers:
                stack.append((cause, False))
                break
            wrappers.add(id(current))
            current = cause
        yield current, branch
        if isinstance(current, BaseExceptionGroup):
            stack.extend((item, True) for item in current.exceptions)


def _classify_database_exception(error: DatabaseException) -> str:
    outcome = error.outcome
    committed = error.committed
    retryable = error.retryable
    if type(committed) is not bool or type(retryable) is not bool:
        return "unknown"
    if not isinstance(outcome, TransactionOutcome):
        return "unknown"
    if isinstance(error, AfterCommitException):
        if outcome is TransactionOutcome.COMMITTED and committed and not retryable:
            return "committed"
        return "unknown"
    if outcome is TransactionOutcome.COMMITTED:
        if committed and not retryable:
            return "committed"
        return "unknown"
    if outcome is TransactionOutcome.UNKNOWN:
        return "unknown"
    if outcome in _DEFINITE_UNCOMMITTED_DB_OUTCOMES:
        if committed:
            return "unknown"
        return "retryable" if retryable else "non_retryable"
    return "unknown"


def _has_unknown_outcome(error: BaseException | None) -> bool:
    if error is None:
        return False
    db_kinds: set[str] = set()
    for current, _ in _iter_exceptions(error):
        if isinstance(current, MessageResultUnknown):
            return True
        if isinstance(current, DatabaseException):
            kind = _classify_database_exception(current)
            if kind == "unknown":
                return True
            db_kinds.add(kind)
    return "committed" in db_kinds and bool(db_kinds - {"committed"})


def _has_irreversible_outcome(error: BaseException | None) -> bool:
    if error is None:
        return False
    for current, _ in _iter_exceptions(error):
        if isinstance(current, (AfterCommitException, MessageResultUnknown)):
            return True
        if isinstance(current, DatabaseException) and _classify_database_exception(current) in {
            "committed",
            "unknown",
        }:
            return True
    return False


def _classify_business_failure(error: BaseException, *, business_entered: bool) -> MessageState:
    # 只有每个业务分支都确认未生效时，才允许重排或保留可重放的消息。
    rejected = False
    for current, branch in _iter_exceptions(error):
        if isinstance(current, BaseExceptionGroup):
            continue
        if isinstance(current, MessageResultUnknown) or (
            branch and isinstance(current, (TimeoutError, ConnectionError))
        ):
            return MessageState.UNKNOWN
        if isinstance(current, DatabaseException):
            kind = _classify_database_exception(current)
            if kind in {"committed", "unknown"}:
                return MessageState.UNKNOWN
            if kind == "non_retryable":
                rejected = True
        elif isinstance(current, MQException):
            if current.error_code not in _DEFINITE_MQ_REJECTION_CODES:
                return MessageState.UNKNOWN
            if current.error_code not in {MQErrorCodes.CAPACITY, MQErrorCodes.CLOSED}:
                rejected = True
        elif isinstance(current, MessageRejected) or (
            not business_entered and isinstance(current, ValidationError)
        ):
            rejected = True
        elif business_entered and branch and not isinstance(current, MessageNotAccepted):
            return MessageState.UNKNOWN
    return MessageState.REJECTED if rejected else MessageState.RETRY


def _classify_interceptor_exit_error(error: BaseException) -> MessageState | None:
    for current, branch in _iter_exceptions(error):
        if isinstance(current, MessageResultUnknown):
            return MessageState.UNKNOWN
        if isinstance(current, DatabaseException):
            if branch:
                return _classify_business_failure(error, business_entered=True)
            if _classify_database_exception(current) in {"committed", "unknown"}:
                return MessageState.UNKNOWN
        if (
            isinstance(current, MQException)
            and current.error_code not in _DEFINITE_MQ_REJECTION_CODES
        ):
            return MessageState.UNKNOWN
    # 没有事务或投递结果的观测错误不参与业务结算。
    return None


class ConsumerInvoker:
    """一次消息一个新的 Security/DI 执行；业务终态与拦截器清理错误分离。"""

    def __init__(self, runtime):
        self.runtime = runtime

    async def invoke(self, handler_type, envelope, context, lease_lost, lock):
        outcome, pending_signal, _ = await self._invoke_with_signal(
            handler_type, envelope, context, lease_lost, lock
        )
        if pending_signal is not None:
            raise pending_signal
        return outcome

    async def _invoke_with_signal(self, handler_type, envelope, context, lease_lost, lock):
        state_box = {
            "business_entered": False,
            "business_outcome": None,
            "pending_signal": None,
            "internal_cancel": False,
        }
        task = asyncio.create_task(
            self._authenticated(handler_type, envelope, context, lock, state_box)
        )
        lost = asyncio.create_task(lease_lost.wait())
        try:
            completed, _ = await asyncio.wait(
                {task, lost},
                timeout=self.runtime.settings.handler_timeout_seconds,
                return_when=asyncio.FIRST_COMPLETED,
            )
            if task in completed:
                outcome = self._result(task, state_box["business_entered"])
                return outcome, state_box["pending_signal"], state_box["business_entered"]
            interruption = MQException(MQErrorCodes.LEASE) if lost in completed else TimeoutError()
        except asyncio.CancelledError as error:
            interruption = error
        finally:
            lost.cancel()
            await asyncio.gather(lost, return_exceptions=True)
        if not isinstance(interruption, asyncio.CancelledError):
            state_box["internal_cancel"] = True
        task.cancel()

        async def drain_task():
            await asyncio.gather(task, return_exceptions=True)

        # 不在业务还运行时释放租约或依赖。抗取消任务继续占用原来的有界槽。
        self.runtime.cancelling += 1
        try:
            _, wait_cancellation = await CleanupUtils.run_cancellation_safe_cleanup(
                drain_task, f"mq-cancel:{context.message_id}"
            )
        finally:
            self.runtime.cancelling -= 1
        pending_signal = state_box["pending_signal"]
        if isinstance(interruption, asyncio.CancelledError) and pending_signal is None:
            pending_signal = interruption
        if wait_cancellation is not None and pending_signal is None:
            pending_signal = wait_cancellation
        if isinstance(interruption, MQException):
            return (
                ConsumeOutcome(MessageState.UNKNOWN, interruption),
                pending_signal,
                state_box["business_entered"],
            )
        if not task.cancelled():
            task_error = task.exception()
            if task_error is None:
                outcome = task.result()
                if outcome.state in {MessageState.SUCCEEDED, MessageState.REJECTED}:
                    return outcome, pending_signal, state_box["business_entered"]
                if outcome.state is MessageState.UNKNOWN:
                    if isinstance(interruption, TimeoutError) and isinstance(
                        outcome.error, asyncio.CancelledError
                    ):
                        return (
                            ConsumeOutcome(
                                MessageState.UNKNOWN, interruption, outcome.observation_errors
                            ),
                            pending_signal,
                            state_box["business_entered"],
                        )
                    return outcome, pending_signal, state_box["business_entered"]
            elif _should_record_signal(task_error, state_box) and pending_signal is None:
                pending_signal = task_error
        if state_box["business_entered"]:
            return ConsumeOutcome(MessageState.UNKNOWN, interruption), pending_signal, True
        state = (
            MessageState.CANCELLED
            if isinstance(interruption, asyncio.CancelledError)
            else MessageState.UNKNOWN
        )
        return ConsumeOutcome(state, interruption), pending_signal, False

    @staticmethod
    def _result(task, business_entered: bool):
        if task.cancelled():
            state = MessageState.UNKNOWN if business_entered else MessageState.CANCELLED
            return ConsumeOutcome(state, asyncio.CancelledError())
        error = task.exception()
        if error is None:
            return task.result()
        if business_entered or _has_irreversible_outcome(error):
            return ConsumeOutcome(MessageState.UNKNOWN, error)
        if (
            isinstance(error, SecurityException)
            and error.error_code in {SecurityErrorCodes.UNAVAILABLE, SecurityErrorCodes.CLOSED}
        ) or RedisRecovery.retryable(error):
            return ConsumeOutcome(MessageState.RETRY, error)
        if (
            isinstance(error, SecurityException)
            and error.error_code is not SecurityErrorCodes.CONFIGURATION
        ) or isinstance(error, (MessageRejected, ValidationError)):
            return ConsumeOutcome(MessageState.REJECTED, error)
        raise error

    async def _authenticated(self, handler_type, envelope, context, lock, state_box):
        runtime = self.runtime
        definition = handler_type.__mq_consumer__
        payload = runtime.codec.payload(envelope)
        proof = runtime.codec.proof(envelope)

        async def execute(raw):
            identity = (
                runtime.security.context.current()
                if envelope.authority == "session"
                else runtime.security.context.current_workload()
            )
            if identity is None:
                raise MessageRejected()
            message = definition.message.model_validate_json(raw, strict=True, extra="forbid")
            handler = runtime.application.container.get(handler_type)
            if not lock.is_valid:
                raise MessageResultUnknown()
            with runtime.monitor.span(
                "mq.consume",
                {
                    "messaging.destination.name": definition.destination,
                    "messaging.consumer.key": definition.key,
                    "messaging.message.id": context.message_id,
                    "messaging.message.attempt": context.attempt,
                },
                kind=SpanKind.CONSUMER,
                parent=runtime.monitor.extract(envelope.trace_headers),
            ) as span:
                outcome = await self._handle(handler, message, context, state_box)
                state_box["business_outcome"] = outcome
                span.set_status(
                    Status(
                        StatusCode.OK
                        if outcome.state is MessageState.SUCCEEDED
                        else StatusCode.ERROR
                    )
                )
                return outcome

        try:
            if envelope.authority == "session":
                if definition.session_policy is None:
                    raise MessageRejected()
                return await runtime.security.run_message(
                    proof,
                    payload,
                    definition.session_policy,
                    execute,
                    audience=definition.destination,
                )
            if envelope.capability not in definition.workload_capabilities:
                raise MessageRejected()
            return await runtime.security.run_workload_message(
                proof,
                payload,
                execute,
                audience=definition.destination,
                capability=envelope.capability,
                domain=definition.workload_domain,
            )
        except BaseException as error:
            business_outcome = state_box["business_outcome"]
            if business_outcome is None:
                raise
            # Security 的退出失败不能抹掉已提交的业务终态；显式未知结果须上提为 UNKNOWN。
            if _has_unknown_outcome(error):
                state = MessageState.UNKNOWN
            elif _has_irreversible_outcome(error) and business_outcome.state not in {
                MessageState.SUCCEEDED,
                MessageState.UNKNOWN,
            }:
                state = MessageState.UNKNOWN
            else:
                state = business_outcome.state
            if _is_control_signal(error):
                if _should_record_signal(error, state_box) and state_box["pending_signal"] is None:
                    state_box["pending_signal"] = error
                return ConsumeOutcome(
                    state,
                    business_outcome.error,
                    business_outcome.observation_errors,
                )
            return ConsumeOutcome(
                state,
                business_outcome.error,
                (*business_outcome.observation_errors, error),
            )

    async def _handle(self, handler, message, context, state_box):
        managers = []
        primary = None
        cleanup_errors = []
        state = MessageState.SUCCEEDED
        try:
            for interceptor_type in self.runtime.interceptors:
                manager = self.runtime.application.container.get(interceptor_type).enter(context)
                await manager.__aenter__()
                managers.append(manager)
            state_box["business_entered"] = True
            await handler.handle(message, context)
        except asyncio.CancelledError as error:
            primary = error
            state = (
                MessageState.UNKNOWN if state_box["business_entered"] else MessageState.CANCELLED
            )
            if _should_record_signal(error, state_box) and state_box["pending_signal"] is None:
                state_box["pending_signal"] = error
        except Exception as error:
            primary = error
            state = _classify_business_failure(
                error, business_entered=state_box["business_entered"]
            )
        except BaseException as error:
            primary, state = error, MessageState.UNKNOWN
            if _should_record_signal(error, state_box) and state_box["pending_signal"] is None:
                state_box["pending_signal"] = error
        finally:
            for manager in reversed(managers):
                try:
                    await manager.__aexit__(
                        type(primary) if primary is not None else None,
                        primary,
                        primary.__traceback__ if primary is not None else None,
                    )
                except BaseException as error:
                    exit_state = _classify_interceptor_exit_error(error)
                    settlement_error = exit_state is not None
                    if exit_state is not None:
                        if _STATE_PRECEDENCE[exit_state] > _STATE_PRECEDENCE[state]:
                            state = exit_state
                        if primary is None:
                            primary = error
                    if _is_control_signal(error):
                        if (
                            _should_record_signal(error, state_box)
                            and state_box["pending_signal"] is None
                        ):
                            state_box["pending_signal"] = error
                    elif not settlement_error or primary is not error:
                        cleanup_errors.append(error)
        return ConsumeOutcome(state, primary, tuple(cleanup_errors))
