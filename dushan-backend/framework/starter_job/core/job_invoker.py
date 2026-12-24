import asyncio
import inspect
import json
from datetime import UTC, datetime

from framework.common.exception.exceptions.base_business_exception import BaseBusinessException
from framework.common.security.sanitizer import Sanitizer
from framework.common.utils.cleanup_utils import CleanupUtils
from framework.starter_database.exception.database_error_translator import DatabaseErrorTranslator
from framework.starter_job.core.job_settlement import (
    classify_job_error_state,
    classify_job_failure,
    has_irreversible_job_outcome,
    has_unknown_job_outcome,
)
from framework.starter_job.definitions.enums.job_state import JobState
from framework.starter_job.model.job_context import JobContext
from framework.starter_job.model.job_outcome import JobOutcome
from framework.starter_job.model.job_record import JobRecord
from framework.starter_monitor.spi.monitor_provider import MonitorProvider
from framework.starter_security.spi.security_execution_provider import SecurityExecutionProvider


def _is_control_signal(error: BaseException) -> bool:
    if isinstance(error, asyncio.CancelledError):
        return True
    if isinstance(error, BaseExceptionGroup):
        return any(_is_control_signal(item) for item in error.exceptions)
    return DatabaseErrorTranslator.contains_exit_signal(error)


class JobInvoker:
    """一次尝试的业务、线程与观测终态；没有 HTTP 等待或进程内重试循环。"""

    def __init__(
        self,
        application,
        security: SecurityExecutionProvider,
        registry,
        records,
        settings,
        monitor: MonitorProvider,
    ):
        self.application, self.security, self.registry = application, security, registry
        self.records, self.settings = records, settings
        self.monitor = monitor
        self.running_threads = 0
        self.timed_out_threads = 0

    async def invoke(self, request):
        outcome, pending_signal, _ = await self._invoke_with_signal(request)
        if pending_signal is not None:
            raise pending_signal
        return outcome

    async def _invoke_with_signal(self, request):
        started = datetime.now(UTC)
        handler_type = self.registry.require(request.definition.handler_key)
        declaration = handler_type.__job__
        context = JobContext(
            request.definition.id,
            declaration.key,
            request.request_id,
            request.attempt,
            request.trigger,
            request.scheduled_at,
        )
        business_outcome: JobOutcome | None = None
        pending_signal: BaseException | None = None
        retryable = False

        async def execute():
            nonlocal business_outcome, pending_signal, retryable
            handler = self.application.container.get(handler_type)
            parameters = self.registry.parameters(request.definition)
            try:
                with self.monitor.span(
                    "job.execute",
                    {
                        "job.key": declaration.key,
                        "job.id": context.job_id,
                        "job.request_id": context.request_id,
                        "job.attempt": context.attempt,
                    },
                ):
                    business_outcome, business_signal, retryable = await self._business(
                        handler, parameters, context, request.definition.timeout_seconds
                    )
                    if business_signal is not None:
                        pending_signal = business_signal
                    return business_outcome
            except BaseException as error:
                if business_outcome is None:
                    raise
                if has_unknown_job_outcome(error):
                    state = JobState.UNKNOWN
                elif has_irreversible_job_outcome(error) and business_outcome.state not in {
                    JobState.SUCCEEDED,
                    JobState.UNKNOWN,
                }:
                    state = JobState.UNKNOWN
                else:
                    state = business_outcome.state
                if _is_control_signal(error):
                    if pending_signal is None:
                        pending_signal = error
                    business_outcome = JobOutcome(
                        state,
                        business_outcome.result,
                        business_outcome.error,
                        business_outcome.observation_errors,
                    )
                    return business_outcome
                business_outcome = JobOutcome(
                    state,
                    business_outcome.result,
                    business_outcome.error,
                    (*business_outcome.observation_errors, error),
                )
                return business_outcome

        try:
            outcome = await self.security.run_workload(
                declaration.source, execute, capability=declaration.capability
            )
        except BaseException as error:
            if business_outcome is not None:
                if has_unknown_job_outcome(error):
                    state = JobState.UNKNOWN
                elif has_irreversible_job_outcome(error) and business_outcome.state not in {
                    JobState.SUCCEEDED,
                    JobState.UNKNOWN,
                }:
                    state = JobState.UNKNOWN
                else:
                    state = business_outcome.state
                if _is_control_signal(error):
                    if pending_signal is None:
                        pending_signal = error
                    outcome = JobOutcome(
                        state,
                        business_outcome.result,
                        business_outcome.error,
                        business_outcome.observation_errors,
                    )
                else:
                    outcome = JobOutcome(
                        state,
                        business_outcome.result,
                        business_outcome.error,
                        (*business_outcome.observation_errors, error),
                    )
            elif _is_control_signal(error):
                state = (
                    JobState.UNKNOWN if has_irreversible_job_outcome(error) else JobState.CANCELLED
                )
                outcome = JobOutcome(state, error=error)
                pending_signal = error
            else:
                state, retryable = classify_job_failure(error, execute_entered=False)
                outcome = JobOutcome(state, error=error)
        errors = list(outcome.observation_errors)
        record_error, record_cancellation = await CleanupUtils.run_cancellation_safe_cleanup(
            lambda: self.record(request, outcome, started),
            f"job-record:{request.request_id}",
        )
        if record_error is not None:
            if _is_control_signal(record_error):
                if pending_signal is None:
                    pending_signal = record_error
            else:
                errors.append(record_error)
        if record_cancellation is not None and pending_signal is None:
            pending_signal = record_cancellation
        return (
            JobOutcome(outcome.state, outcome.result, outcome.error, tuple(errors)),
            pending_signal,
            retryable and outcome.state is JobState.FAILED,
        )

    async def _business(self, handler, parameters, context, timeout):
        """在执行入口判定是否可重试，连同本次结果和待传播信号交给调度器。"""
        deadline = asyncio.get_running_loop().time() + timeout
        execute_entered = False
        execute_completed = False
        result = None
        try:
            async with asyncio.timeout_at(deadline):
                execute = await handler.pre_execute(context)
            if type(execute) is not bool:
                raise TypeError("pre_execute 必须返回布尔值")
            if execute is False:
                return JobOutcome(JobState.SKIPPED), None, False
            execute_entered = True
            if inspect.iscoroutinefunction(handler.execute):
                async with asyncio.timeout_at(deadline):
                    result = await handler.execute(parameters, context)
                    execute_completed = True
                    await handler.post_execute(result, context)
            else:
                remaining = deadline - asyncio.get_running_loop().time()
                if remaining <= 0:
                    raise TimeoutError()
                result, interruption, thread_signal = await self._thread(
                    handler.execute, parameters, context, remaining
                )
                if interruption is not None:
                    outcome = JobOutcome(JobState.UNKNOWN, result, error=interruption)
                    return outcome, thread_signal, False
                execute_completed = True
                async with asyncio.timeout_at(deadline):
                    await handler.post_execute(result, context)
            return JobOutcome(JobState.SUCCEEDED, result), None, False
        except asyncio.CancelledError as error:
            state = JobState.UNKNOWN if execute_entered else JobState.CANCELLED
            outcome = JobOutcome(state, result if execute_completed else None, error=error)
            return outcome, error, False
        except TimeoutError as error:
            state = JobState.UNKNOWN if execute_completed else JobState.TIMED_OUT
            outcome = JobOutcome(state, result if execute_completed else None, error=error)
            return outcome, None, False
        except Exception as error:
            if execute_completed:
                return JobOutcome(JobState.UNKNOWN, result, error=error), None, False
            state, retryable = classify_job_failure(error, execute_entered=execute_entered)
            if state is JobState.UNKNOWN:
                return JobOutcome(state, error=error), None, False
            try:
                # 异常钩子与结果记录共用观测预算，不延长业务执行期限。
                async with asyncio.timeout(self.settings.record_timeout_seconds):
                    state = await handler.on_error(error, context)
                if state not in {JobState.FAILED, JobState.SKIPPED, JobState.UNKNOWN}:
                    raise ValueError("异常钩子只可返回 failed、skipped 或 unknown")
                return JobOutcome(state, error=error), None, retryable
            except asyncio.CancelledError as hook_cancel:
                return JobOutcome(JobState.UNKNOWN, error=error), hook_cancel, False
            except Exception as hook_error:
                hook_state = classify_job_error_state(hook_error)
                return (
                    JobOutcome(hook_state, error=error, observation_errors=(hook_error,)),
                    None,
                    retryable,
                )
            except BaseException as hook_signal:
                return JobOutcome(JobState.UNKNOWN, error=error), hook_signal, False
        except BaseException as error:
            signal = error if _is_control_signal(error) else None
            state = (
                JobState.UNKNOWN
                if execute_entered or has_irreversible_job_outcome(error)
                else JobState.CANCELLED
            )
            outcome = JobOutcome(state, result if execute_completed else None, error=error)
            return outcome, signal, False

    async def _thread(self, callback, parameters, context, timeout):
        self.running_threads += 1
        task = asyncio.create_task(asyncio.to_thread(callback, parameters, context))
        interruption = None
        signal = None
        try:
            try:
                async with asyncio.timeout(timeout):
                    return await asyncio.shield(task), None, None
            except TimeoutError as error:
                interruption = error
                self.timed_out_threads += 1
            except asyncio.CancelledError as error:
                interruption = error
                signal = error
                self.timed_out_threads += 1
            # Python 线程无法强杀，直到实际退出才释放 DI/身份上下文及执行名额。
            thread_box = {}

            async def await_thread():
                thread_box["value"] = await task

            thread_error, wait_cancellation = await CleanupUtils.run_cancellation_safe_cleanup(
                await_thread, f"job-thread:{context.request_id}"
            )
            if wait_cancellation is not None and signal is None:
                signal = wait_cancellation
            if thread_error is not None:
                if DatabaseErrorTranslator.contains_exit_signal(thread_error) and signal is None:
                    signal = thread_error
                elif isinstance(thread_error, Exception):
                    interruption.add_note(f"线程终态异常：{type(thread_error).__name__}")
                value = None
            else:
                value = thread_box["value"]
            return value, interruption, signal
        finally:
            self.running_threads -= 1
            if interruption is not None:
                self.timed_out_threads -= 1

    async def record(self, request, outcome, started):
        summary = (
            type(outcome.error).__name__
            if outcome.error is not None
            else json.dumps(Sanitizer.sanitize_log_value(outcome.result), ensure_ascii=False)
        )
        if isinstance(outcome.error, BaseBusinessException):
            summary += f" ({outcome.error.error_code.code})"
        record = JobRecord(
            request_id=request.request_id,
            job_id=request.definition.id,
            handler_key=request.definition.handler_key,
            attempt=request.attempt,
            trigger=request.trigger,
            state=outcome.state,
            started_at=started,
            finished_at=datetime.now(UTC),
            summary=summary[: self.settings.result_max_length],
        )
        async with asyncio.timeout(self.settings.record_timeout_seconds):
            await self.records.record(record)
