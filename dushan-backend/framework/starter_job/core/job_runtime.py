import asyncio
import hashlib
from collections import Counter
from contextvars import Context
from datetime import UTC, datetime, timedelta
from uuid import uuid4

from apscheduler.events import EVENT_SCHEDULER_SHUTDOWN
from apscheduler.jobstores.memory import MemoryJobStore
from apscheduler.schedulers.asyncio import AsyncIOScheduler
from apscheduler.schedulers.base import STATE_RUNNING
from loguru import logger

from framework.common.utils.asyncio_utils import AsyncioUtils
from framework.starter_cache.exception.redis_recovery import RedisRecovery
from framework.starter_cache.lock.redis_lease_lock import RedisLeaseLock
from framework.starter_database.definitions.constants.database_error_codes import DatabaseErrorCodes
from framework.starter_database.exception.database_exception import DatabaseException
from framework.starter_database.exception.transaction_outcome import TransactionOutcome
from framework.starter_di.context.application_state_enum import ApplicationStateEnum
from framework.starter_job.core.job_invoker import JobInvoker
from framework.starter_job.core.job_settlement import _ReadFailure, has_irreversible_job_outcome
from framework.starter_job.cron.standard_cron_trigger import StandardCronTrigger
from framework.starter_job.definitions.constants.job_error_codes import JobErrorCodes
from framework.starter_job.definitions.enums.job_state import JobState
from framework.starter_job.definitions.enums.job_trigger_kind import JobTriggerKind
from framework.starter_job.exception.job_exception import JobException
from framework.starter_job.exception.job_result_unknown import JobResultUnknown
from framework.starter_job.model.job_definition import JobDefinition
from framework.starter_job.model.job_outcome import JobOutcome
from framework.starter_job.model.job_request import JobRequest
from framework.starter_monitor.spi.monitor_provider import MonitorProvider
from framework.starter_security.spi.security_execution_provider import SecurityExecutionProvider


class JobRuntime:
    """内存调度副本、单 owner 信箱和有界执行；业务定义始终由 SPI 提供。"""

    def __init__(
        self,
        settings,
        application,
        registry,
        definitions,
        requests,
        records,
        security: SecurityExecutionProvider,
        cache,
        monitor: MonitorProvider,
    ):
        self.settings, self.application, self.registry = settings, application, registry
        self.definitions, self.requests, self.cache = definitions, requests, cache
        self.invoker = JobInvoker(application, security, registry, records, settings, monitor)
        self.scheduler = AsyncIOScheduler(
            jobstores={"default": MemoryJobStore()},
            timezone=registry.timezone,
            job_defaults={"coalesce": True, "max_instances": 1, "misfire_grace_time": None},
        )
        self.plans = {}
        self.running = {}
        self.counts = Counter()
        self.lease = None
        self.owner = False
        self.accepting = False
        self.phase = "new"
        self.failure = None
        self.observation_failures = 0
        self.recovery_attempts = 0
        self._stop = asyncio.Event()
        self._renew_stop = asyncio.Event()
        self._loop_task = None
        self._renew_task = None
        self._closing = None
        self._sync_lock = asyncio.Lock()

    @property
    def is_ready(self) -> bool:
        """待命进程检查主循环，owner 还必须持有有效租约并实际运行调度器。"""
        if (
            not self.accepting
            or self.application.state is not ApplicationStateEnum.READY
            or self.phase not in {"client", "running"}
            or self.failure is not None
            or self._closing is not None
            or self._loop_task is None
            or self._loop_task.done()
        ):
            return False
        if not self.owner:
            return self.phase == "client"
        return (
            self.phase == "running"
            and self.lease is not None
            and self.lease.is_valid
            and self._renew_task is not None
            and not self._renew_task.done()
            and self.scheduler.state == STATE_RUNNING
        )

    async def _timed_call(self, callback):
        async with asyncio.timeout(self.settings.command_timeout_seconds):
            return await callback()

    async def _call(self, callback, *, read_only=False):
        """只在调度控制链标记读写来源，手动提交保持原始异常。"""
        try:
            return await self._timed_call(callback)
        except DatabaseException as error:
            if read_only and error.outcome is None:
                raise _ReadFailure() from error
            raise
        except (TimeoutError, ConnectionError) as error:
            if read_only:
                raise
            # 写调用在事务层之外超时或断线，不能据此推断回滚。
            raise JobResultUnknown() from error

    async def open(self):
        if any(
            value is None
            for value in (
                self.definitions,
                self.requests,
                self.invoker.records,
                self.invoker.security,
            )
        ):
            raise JobException(JobErrorCodes.CONFIGURATION)
        self.phase = "starting"
        logger.info("【JobStarter】开始初始化任务运行时")
        if self.settings.owner_enabled:
            self.lease = self._new_lease()
            self.owner = await self.lease.acquire()
            logger.info(
                "【JobStarter】调度所有权申请结果：{}",
                "已取得 owner 租约" if self.owner else "未取得租约，以 client 模式运行",
            )
            if self.owner:
                lease = self.lease
                self.scheduler.start(paused=True)
                logger.info("【JobStarter】调度器已创建并暂停，开始同步任务定义")
                self._renew_task = asyncio.create_task(
                    self._renew(lease), context=Context(), name="job-owner-renew"
                )
                await self.reconcile()
                logger.info("【JobStarter】任务定义同步完成：启用 {} 个", len(self.plans))
                for definition in self.plans.values():
                    logger.debug(
                        "【JobStarter】任务 id={} handler={} cron={}",
                        definition.id,
                        definition.handler_key,
                        definition.cron,
                    )
        else:
            logger.info("【JobStarter】owner 未启用，以 client 模式运行，不加载调度计划")
        self.phase = "waiting" if self.owner else "client"
        self.accepting = True
        logger.info(
            "【JobStarter】资源初始化完成：模式={}，等待宿主激活",
            "owner" if self.owner else "client",
        )

    async def activate(self):
        """由宿主在依赖激活后直接等待；调度器恢复完成才返回。"""
        if (
            self.application.state is not ApplicationStateEnum.READY
            or self.phase not in {"waiting", "client"}
            or self._loop_task is not None
        ):
            raise JobException(JobErrorCodes.CLOSED)
        if self.owner:
            self._require_owner()
            self.scheduler.resume()
            self.phase = "running"
        self._loop_task = asyncio.create_task(
            self._loop(), context=Context(), name="job-owner-loop"
        )
        logger.info(
            "【JobStarter】激活完成：{}", "任务调度开始运行" if self.owner else "client 模式已就绪"
        )

    def _require_lease(self, lease):
        if not JobRuntime._has_valid_lease(self, lease):
            raise JobException(JobErrorCodes.OWNER)

    def _require_owner(self):
        self._require_lease(self.lease)

    def _new_lease(self):
        key = self.settings.owner_key()
        return RedisLeaseLock(
            self.cache.get_client(key),
            self.cache.build_full_key(key, self.settings.namespace),
            self.settings.owner_lease_seconds,
            0,
            command_timeout_seconds=self.settings.command_timeout_seconds,
        )

    async def _recover_owner(self):
        # 正常待命实例尝试竞选不代表故障；取得所有权后才进入调度器恢复阶段。
        if self.phase != "client":
            self.phase = "recovering"
        if self._renew_task is not None:
            self._renew_task.cancel()
            await asyncio.gather(self._renew_task, return_exceptions=True)
            self._renew_task = None
        # 旧续租可能在取消的同一刻以致命异常结束；保留该原因，交 _loop 以 failed 终止。
        if JobRuntime._is_fatal_failure(self.failure):
            return
        if self.lease is not None and self.lease.release_required:
            await self.lease.release()
        lease = self._new_lease()
        self.lease = lease
        self.owner = await lease.acquire()
        if self._stop.is_set():
            if self.owner:
                await lease.release()
                self.owner = False
            return
        if not self.owner:
            self.phase = "client"
            self.failure = None
            return
        self.phase = "recovering"
        if self.application.state is not ApplicationStateEnum.READY:
            await lease.release()
            self.owner = False
            return
        if not self.scheduler.running:
            self.scheduler.start(paused=True)
        self._renew_task = asyncio.create_task(
            self._renew(lease), context=Context(), name="job-owner-renew"
        )
        await self.reconcile()
        if self._stop.is_set():
            return
        self._require_lease(lease)
        self.scheduler.resume()
        self.phase = "running"
        self.failure = None
        logger.info("Job 已自动恢复调度所有权")

    @staticmethod
    def _is_fatal_failure(error) -> bool:
        if has_irreversible_job_outcome(error):
            return True
        if isinstance(error, _ReadFailure):
            error = error.__cause__
        if isinstance(error, ExceptionGroup):
            return any(JobRuntime._is_fatal_failure(item) for item in error.exceptions)
        if isinstance(error, DatabaseException):
            if error.error_code is DatabaseErrorCodes.DEADLOCK:
                return error.outcome is not TransactionOutcome.ROLLED_BACK
            if error.error_code in (
                DatabaseErrorCodes.POOL_TIMEOUT,
                DatabaseErrorCodes.STATEMENT_TIMEOUT,
            ):
                return False
            if error.error_code is DatabaseErrorCodes.CONNECTION_FAILED:
                # 连接类错误也包括拒绝登录，不能把整个类别都当作断线。
                return not (
                    error.context.get("dialect") in {"mysql", "oceanbase"}
                    and error.context.get("vendor_code") in {1040, 2002, 2003, 2006, 2013}
                )
            return True
        if isinstance(error, JobException):
            return error.error_code is not JobErrorCodes.OWNER
        return error is not None and not RedisRecovery.retryable(error)

    def _lose_owner(self, error=None):
        was_owner = self.owner
        self.owner = False
        if self._renew_task is not None and self._renew_task is not asyncio.current_task():
            self._renew_task.cancel()
        if self.scheduler.running:
            self.scheduler.pause()
        if self.phase in {"closing", "closed"}:
            return
        if not was_owner and (self.phase == "failed" or JobRuntime._is_fatal_failure(self.failure)):
            return
        self.phase = "owner_lost"
        if was_owner:
            self.failure = error
        elif error is not None and not (
            isinstance(error, JobException) and error.error_code is JobErrorCodes.OWNER
        ):
            if JobRuntime._is_fatal_failure(error) or self.failure is None:
                self.failure = error

    async def _renew(self, lease):
        while not self._renew_stop.is_set() and self.lease is lease:
            try:
                await asyncio.wait_for(self._renew_stop.wait(), self.settings.owner_renew_seconds)
                return
            except TimeoutError:
                pass
            if self.lease is not lease:
                return
            try:
                if not await lease.renew():
                    if self.lease is lease:
                        self._lose_owner()
                    return
            except Exception as error:
                if self.lease is lease:
                    self._lose_owner(error)
                logger.error("Job owner 续租失败，停止新触发：{}", type(error).__name__)
                return

    async def reconcile(self):
        lease = self.lease
        self._require_lease(lease)
        async with self._sync_lock:
            self._require_lease(lease)
            try:
                definitions = await self._call(self.definitions.list_definitions, read_only=True)
                self._require_lease(lease)
                if (
                    not isinstance(definitions, tuple)
                    or len(definitions) > self.settings.max_jobs
                    or any(not isinstance(item, JobDefinition) for item in definitions)
                ):
                    raise JobException(JobErrorCodes.CONFIGURATION)
            except Exception:
                if JobRuntime._has_valid_lease(self, lease):
                    self.scheduler.remove_all_jobs()
                    self.plans.clear()
                raise
            incoming = {}
            seen = set()
            errors = []
            for definition in definitions:
                if self._stop.is_set():
                    return
                self._require_lease(lease)
                if definition.id in seen:
                    self.scheduler.remove_all_jobs()
                    self.plans.clear()
                    raise JobException(JobErrorCodes.CONFIGURATION)
                seen.add(definition.id)
                if not definition.enabled:
                    continue
                try:
                    schedule = self.registry.validate(definition)
                    self._require_lease(lease)
                    incoming[definition.id] = definition.model_copy(deep=True)
                    if self.plans.get(definition.id) != definition:
                        Context().run(
                            self.scheduler.add_job,
                            self._scheduled,
                            trigger=StandardCronTrigger(schedule),
                            args=(definition.id,),
                            id=definition.id,
                            replace_existing=True,
                        )
                    await self._submit_latest(definition, schedule, lease)
                except Exception as error:
                    if isinstance(error, JobException) and error.error_code is JobErrorCodes.OWNER:
                        raise
                    incoming.pop(definition.id, None)
                    if (
                        JobRuntime._has_valid_lease(self, lease)
                        and self.scheduler.get_job(definition.id) is not None
                    ):
                        self.scheduler.remove_job(definition.id)
                    errors.append(error)
            self._require_lease(lease)
            for job in self.scheduler.get_jobs():
                if job.id not in incoming:
                    self.scheduler.remove_job(job.id)
            self.plans = incoming
            if errors:
                raise ExceptionGroup("任务同步失败；相关计划已移除", errors)

    async def _submit_latest(self, definition, schedule, lease):
        self._require_lease(lease)
        now = datetime.now(UTC)
        due = schedule.previous(now)
        checkpoint = await self._call(
            lambda: self.requests.checkpoint(definition.id), read_only=True
        )
        self._require_lease(lease)
        if due < definition.effective_at or checkpoint is not None and due <= checkpoint:
            return
        identity = hashlib.sha256(
            f"{definition.id}:{definition.revision}:{due.isoformat()}".encode()
        ).hexdigest()
        request = JobRequest(
            request_id=identity,
            definition=definition.model_copy(deep=True),
            trigger=JobTriggerKind.SCHEDULED,
            scheduled_at=due,
            ready_at=now,
            attempt=1,
        )
        await self._call(
            lambda: self.requests.submit(request, pending_limit=self.settings.pending_limit)
        )

    async def _scheduled(self, job_id):
        lease = self.lease
        if not self.owner or self.application.state is not ApplicationStateEnum.READY:
            return
        if not JobRuntime._has_valid_lease(self, lease):
            if self.lease is lease:
                self._lose_owner()
            return
        with self.application.execution():
            definition = self.plans.get(job_id)
            if definition is not None:
                try:
                    await self._submit_latest(definition, self.registry.validate(definition), lease)
                except JobException as error:
                    if error.error_code is JobErrorCodes.OWNER:
                        if self.owner and self.lease is lease:
                            self._lose_owner()
                        return
                    raise

    async def submit_manual(self, job_id):
        if not self.accepting:
            raise JobException(JobErrorCodes.CLOSED)
        definition = await self._timed_call(lambda: self.definitions.get_definition(job_id))
        if definition is None or not definition.enabled:
            raise JobException(JobErrorCodes.DISABLED)
        self.registry.validate(definition)
        now = datetime.now(UTC)
        request = JobRequest(
            request_id=uuid4().hex,
            definition=definition.model_copy(deep=True),
            trigger=JobTriggerKind.MANUAL,
            scheduled_at=now,
            ready_at=now,
            attempt=1,
        )
        await self._timed_call(
            lambda: self.requests.submit(request, pending_limit=self.settings.pending_limit)
        )
        return request.request_id

    async def _loop(self):
        next_sync = asyncio.get_running_loop().time() + self.settings.reconciliation_seconds
        delay = self.settings.reconnect_initial_seconds
        while not self._stop.is_set() and self.application.state is ApplicationStateEnum.READY:
            if self.owner and (self.lease is None or not self.lease.is_valid):
                self._lose_owner()
            if not self.owner and (
                self.phase == "failed" or JobRuntime._is_fatal_failure(self.failure)
            ):
                self.phase = "failed"
                break
            if not self.owner and self.settings.owner_enabled:
                try:
                    with self.application.execution():
                        await self._recover_owner()
                    if self.owner:
                        delay = self.settings.reconnect_initial_seconds
                        next_sync = (
                            asyncio.get_running_loop().time() + self.settings.reconciliation_seconds
                        )
                except Exception as error:
                    self._lose_owner(error)
                    if JobRuntime._is_fatal_failure(self.failure) or JobRuntime._is_fatal_failure(
                        error
                    ):
                        self.phase = "failed"
                        break
                    self.phase = "recovering"
                    self.recovery_attempts += 1
                    if (
                        self.recovery_attempts == 1
                        or self.recovery_attempts % self.settings.reconnect_alert_after == 0
                    ):
                        logger.log(
                            "ERROR"
                            if self.recovery_attempts >= self.settings.reconnect_alert_after
                            else "WARNING",
                            "Job 正在自动恢复 attempt={} delay={} error_type={}",
                            self.recovery_attempts,
                            delay,
                            type(error).__name__,
                        )
                if not self.owner:
                    try:
                        await asyncio.wait_for(self._stop.wait(), delay)
                    except TimeoutError:
                        pass
                    delay = min(self.settings.reconnect_max_seconds, delay * 2)
                    continue
            if self.owner:
                lease = self.lease
                try:
                    with self.application.execution():
                        changed = await self._call(self.requests.consume_changes, read_only=True)
                        if not JobRuntime._has_valid_lease(self, lease):
                            if self.owner and self.lease is lease:
                                self._lose_owner()
                            continue
                        if changed or asyncio.get_running_loop().time() >= next_sync:
                            try:
                                await self.reconcile()
                                if JobRuntime._has_valid_lease(self, lease):
                                    self.failure = None
                            except Exception as error:
                                if RedisRecovery.retryable(error) or (
                                    isinstance(error, JobException)
                                    and error.error_code is JobErrorCodes.OWNER
                                ):
                                    raise
                                if JobRuntime._has_valid_lease(self, lease):
                                    self.failure = error
                                    logger.error(
                                        "Job 周期同步失败，已按任务 fail-closed：{}",
                                        type(error).__name__,
                                    )
                            next_sync = (
                                asyncio.get_running_loop().time()
                                + self.settings.reconciliation_seconds
                            )
                        if not JobRuntime._has_valid_lease(self, lease):
                            if self.owner and self.lease is lease:
                                self._lose_owner()
                            continue
                        await self._dispatch()
                except Exception as error:
                    if not self.owner:
                        if self.phase == "failed" or JobRuntime._is_fatal_failure(self.failure):
                            logger.error(
                                "Job 已记录致命故障，忽略失主后异常：{}",
                                type(error).__name__,
                            )
                            self.phase = "failed"
                            break
                        if (
                            isinstance(error, JobException)
                            and error.error_code is JobErrorCodes.OWNER
                        ):
                            continue
                        if JobRuntime._is_fatal_failure(error):
                            self._lose_owner(error)
                            self.phase = "failed"
                            logger.error(
                                "Job owner 控制循环失败，停止新执行：{}",
                                type(error).__name__,
                            )
                            break
                        logger.error(
                            "Job 失主后控制循环遇可恢复异常：{}",
                            type(error).__name__,
                        )
                        continue
                    if isinstance(error, JobException) and error.error_code is JobErrorCodes.OWNER:
                        if self.lease is None or not self.lease.is_valid:
                            self._lose_owner()
                            continue
                    self._lose_owner(error)
                    logger.error("Job owner 控制循环失败，停止新执行：{}", type(error).__name__)
                    if JobRuntime._is_fatal_failure(self.failure) or JobRuntime._is_fatal_failure(
                        error
                    ):
                        self.phase = "failed"
                        break
            try:
                await asyncio.wait_for(self._stop.wait(), self.settings.poll_seconds)
            except TimeoutError:
                pass

    async def _dispatch(self):
        while not self._stop.is_set() and len(self.running) < self.settings.concurrency:
            lease = self.lease
            if not JobRuntime._has_valid_lease(self, lease):
                if self.owner and self.lease is lease:
                    self._lose_owner()
                return
            excluded = frozenset(
                job_id
                for job_id, count in self.counts.items()
                if job_id not in self.plans or count >= self.plans[job_id].max_instances
            )
            request = await self._call(
                lambda: self.requests.claim(
                    lease.owner_token, exclude_jobs=excluded, now=datetime.now(UTC)
                )
            )
            if request is None:
                return
            if (
                not JobRuntime._has_valid_lease(self, lease)
                or self._stop.is_set()
                or self.application.state is not ApplicationStateEnum.READY
            ):
                await JobRuntime._return_unexecuted_request(self, request, lease)
                if self.owner and self.lease is lease:
                    self._lose_owner()
                return
            job_id = request.definition.id
            if self.counts[job_id] >= request.definition.max_instances:
                returned = await JobRuntime._return_unexecuted_request(self, request, lease)
                if not returned and self.owner and self.lease is lease:
                    self._lose_owner()
                return
            self.counts[job_id] += 1
            task = self.application.tasks.create_task(
                self._execute_request, request, lease, name="job-" + request.request_id
            )
            self.running[request.request_id] = (job_id, task)
            task.add_done_callback(
                lambda completed, identifier=request.request_id, claim_lease=lease: self._completed(
                    identifier, completed, claim_lease
                )
            )

    def _completed(self, request_id, task, lease):
        job_id, _ = self.running.pop(request_id)
        self.counts[job_id] -= 1
        if not self.counts[job_id]:
            del self.counts[job_id]
        if task.cancelled():
            return
        error = task.exception()
        if error is None:
            return
        if self.owner and self.lease is lease:
            self._lose_owner(error)
        else:
            logger.error(
                "Job 失主或旧租约任务异常退出 request_id={} error_type={}",
                request_id,
                type(error).__name__,
            )

    @staticmethod
    def _has_valid_lease(runtime, lease) -> bool:
        return bool(
            runtime.owner and lease is not None and runtime.lease is lease and lease.is_valid
        )

    @staticmethod
    async def _return_unexecuted_request(runtime, request, lease) -> bool:
        try:
            await runtime._call(lambda: runtime.requests.retry(request, lease.owner_token))
            return True
        except JobException as error:
            if error.error_code is JobErrorCodes.OWNER:
                logger.info(
                    "Job 失主后请求已被接管，跳过未执行退回 request_id={}",
                    request.request_id,
                )
                return False
            raise

    async def _execute_request(self, request, lease):
        if not JobRuntime._has_valid_lease(self, lease):
            await JobRuntime._return_unexecuted_request(self, request, lease)
            return
        current = await self._call(
            lambda: self.definitions.get_definition(request.definition.id), read_only=True
        )
        if not JobRuntime._has_valid_lease(self, lease):
            await JobRuntime._return_unexecuted_request(self, request, lease)
            return
        started = datetime.now(UTC)
        pending_signal = None
        retryable = False
        if current is None or not current.enabled or current != request.definition:
            outcome = JobOutcome(JobState.SKIPPED, error=JobException(JobErrorCodes.SNAPSHOT))
            await self._record_only(request, outcome, started)
        elif (
            request.trigger is JobTriggerKind.SCHEDULED
            and request.attempt == 1
            and started - request.scheduled_at
            > timedelta(seconds=self.settings.misfire_grace_seconds)
        ):
            outcome = JobOutcome(JobState.SKIPPED, result="misfire_grace_exceeded")
            await self._record_only(request, outcome, started)
        else:
            self.registry.validate(current)
            outcome, pending_signal, retryable = await self.invoker._invoke_with_signal(request)
        self.observation_failures += len(outcome.observation_errors)
        if (
            pending_signal is None
            and outcome.state is JobState.FAILED
            and retryable
            and request.attempt <= request.definition.max_retries
            and self.owner
            and self.lease is lease
            and lease.is_valid
            and self.accepting
        ):
            delay = min(
                self.settings.max_retry_seconds,
                request.definition.retry_seconds
                * request.definition.retry_backoff ** (request.attempt - 1),
            )
            retry = request.model_copy(
                update={
                    "attempt": request.attempt + 1,
                    "ready_at": datetime.now(UTC) + timedelta(seconds=delay),
                }
            )
            await self._call(lambda: self.requests.retry(retry, lease.owner_token))
            return

        must_stop = (
            outcome.state in {JobState.FAILED, JobState.TIMED_OUT, JobState.UNKNOWN}
            and request.definition.stop_after_failure
        )

        async def finalize():
            try:
                await self._call(
                    lambda: self.requests.finish(
                        request.request_id, lease.owner_token, outcome.state
                    )
                )
                if not must_stop:
                    return
                await self._call(
                    lambda: self.definitions.stop_definition(
                        request.definition.id, request.definition.revision
                    )
                )
            except (Exception, asyncio.CancelledError) as error:
                if must_stop:
                    # 结算、按版本停用是两次写入，任一步失败都不能重新竞选并派发旧计划。
                    self._stop.set()
                    self._lose_owner(
                        JobException(cause=error) if isinstance(error, Exception) else error
                    )
                    if self.phase not in {"closing", "closed"}:
                        self.phase = "failed"
                raise
            if (
                JobRuntime._has_valid_lease(self, lease)
                and self.scheduler.get_job(request.definition.id) is not None
            ):
                self.scheduler.remove_job(request.definition.id)

        if pending_signal is not None:
            await AsyncioUtils.run_cancellation_shielded(finalize(), propagate_cancellation=False)
            raise pending_signal
        await finalize()

    async def _record_only(self, request, outcome, started):
        try:
            await AsyncioUtils.run_cancellation_shielded(
                self.invoker.record(request, outcome, started)
            )
        except Exception as error:
            self.observation_failures += 1
            logger.error("Job 观测失败，业务终态保持：{}", type(error).__name__)

    async def close(self):
        if self._closing is None:
            self._closing = asyncio.create_task(self._close(), name="job-close")
        await asyncio.shield(self._closing)

    async def _close(self):
        self.accepting = False
        self.phase = "closing"
        if self.scheduler.running:
            self.scheduler.pause()
        self._stop.set()
        tasks = [task for task in (self._loop_task,) if task is not None]
        if tasks:
            await asyncio.gather(*tasks, return_exceptions=True)
        running = [task for _, task in self.running.values()]
        if running:
            _, pending = await asyncio.wait(running, timeout=self.settings.shutdown_seconds)
            for task in pending:
                task.cancel()
            await asyncio.gather(*running, return_exceptions=True)
        self._renew_stop.set()
        if self._renew_task is not None:
            await asyncio.gather(self._renew_task, return_exceptions=True)
        try:
            if self.lease is not None and self.lease.release_required:
                try:
                    await self.lease.release()
                except Exception as error:
                    if not RedisRecovery.retryable(error):
                        raise
                    logger.warning(
                        "Job 已停止，无法释放的远端租约将按 TTL 到期 error_type={}",
                        type(error).__name__,
                    )
        finally:
            if self.scheduler.running:
                closed = asyncio.Event()
                self.scheduler.add_listener(lambda event: closed.set(), EVENT_SCHEDULER_SHUTDOWN)
                self.scheduler.shutdown(wait=False)
                await closed.wait()
            self.owner = False
            self.phase = "closed"

    def status(self):
        return {
            "phase": self.phase,
            "owner": self.owner and self.lease is not None and self.lease.is_valid,
            "plans": len(self.plans),
            "running": len(self.running),
            "running_threads": self.invoker.running_threads,
            "timed_out_threads": self.invoker.timed_out_threads,
            "observation_failures": self.observation_failures,
            "recovery_attempts": self.recovery_attempts,
            "failure": None if self.failure is None else type(self.failure).__name__,
        }
