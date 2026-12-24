import asyncio
import inspect
import shutil
import sys
import threading
import time
from contextlib import aclosing, asynccontextmanager
from contextvars import Context
from pathlib import Path
from types import SimpleNamespace
from uuid import uuid4

import pytest
import pytest_asyncio
import yaml
from httpx import ASGITransport, AsyncClient
from redis import Redis

from fixtures.config_factory import ConfigFactory
from fixtures.database_fixtures import bind_application_database, owned_mysql_checkout
from fixtures.resource_ownership import ResourceOwnershipError, verify_live_redis
from framework.starter_database.connection.connection_factory import ConnectionFactory
from framework.starter_database.id.snowflake_utils import SnowflakeUtils
from server.routing.application_health import ApplicationHealth
from server.starter_server import StarterServer

pytestmark = pytest.mark.asyncio(loop_scope="module")
HEALTH_APP_SNOWFLAKE_MACHINE_ID = 968
STANDBY_APP_SNOWFLAKE_MACHINE_ID = 969
STANDBY_THREAD_NAME = "health-standby-app"
_HEALTH_REDIS_PATTERNS = ("mq:health-*", "job:owner:health-*", "websocket:health-*")


@asynccontextmanager
async def _preserve_primary_cause(context_manager):
    """进入并退出异步上下文，当主体与收尾同时异常时保留首因并附记收尾异常。"""
    entered = await context_manager.__aenter__()
    primary: BaseException | None = None
    try:
        yield entered
    except BaseException as error:
        primary = error
    if primary is None:
        await context_manager.__aexit__(None, None, None)
        return
    try:
        await context_manager.__aexit__(type(primary), primary, primary.__traceback__)
    except BaseException as teardown_error:
        primary.add_note(f"teardown 二次异常 ({type(teardown_error).__name__}): {teardown_error}")
    raise primary


def _cleanup_health_redis_namespace(infra_database, namespace: str) -> None:
    """仅回收本次健康检查应用专用命名空间在 Redis 逻辑库 0 留下的运行键。"""
    resources = infra_database[0]
    infra_database.lease.assert_redis_exclusive(0)
    with Redis(
        host="127.0.0.1",
        port=resources["redis_port"],
        db=0,
        decode_responses=True,
        socket_timeout=5.0,
        socket_connect_timeout=5.0,
    ) as client:
        verify_live_redis(client, resources, db=0, repo_root=infra_database.lease.repo_root)
        for pattern in (
            f"mq:{namespace}-mq.*",
            f"job:owner:{namespace}-job*",
            f"websocket:{namespace}-websocket:*",
        ):
            keys = list(client.scan_iter(match=pattern))
            if keys:
                client.delete(*keys)


async def _assert_probe_cancellation_preserves_primary_cause(
    request_factory,
    entered: asyncio.Event,
    finished: asyncio.Event,
    *,
    timeout_seconds: float = 2.0,
) -> None:
    """分阶段核验探针进入、取消传播与收尾，并在任一阶段失败时保留原始首因。"""
    request = asyncio.create_task(request_factory())
    primary: BaseException | None = None
    try:
        enter_waiter = asyncio.create_task(entered.wait())
        try:
            done, _ = await asyncio.wait(
                {enter_waiter, request},
                timeout=timeout_seconds,
                return_when=asyncio.FIRST_COMPLETED,
            )
        finally:
            if not enter_waiter.done():
                enter_waiter.cancel()
                await asyncio.gather(enter_waiter, return_exceptions=True)

        if enter_waiter not in done:
            if request.done():
                if request.cancelled():
                    raise AssertionError("健康探针在进入阻塞点前被提前取消 (stage=enter)")
                request_error = request.exception()
                if request_error is not None:
                    raise AssertionError(
                        f"健康探针在进入阻塞点前异常退出 (stage=enter, "
                        f"error_type={type(request_error).__name__})"
                    ) from request_error
                result = request.result()
                raise AssertionError(
                    f"健康探针未进入阻塞点即返回结果 (stage=enter, result={result!r})"
                )
            raise AssertionError("等待健康探针进入阻塞点超时 (stage=enter)")

        request.cancel()
        try:
            result = await asyncio.wait_for(request, timeout_seconds)
        except asyncio.CancelledError:
            current = asyncio.current_task()
            if not request.cancelled() or (current is not None and current.cancelling() > 0):
                raise
        except TimeoutError as cancel_timeout:
            raise AssertionError("健康探针取消信号传播超时 (stage=cancel)") from cancel_timeout
        except BaseException as cancel_error:
            raise AssertionError(
                f"健康探针取消阶段抛出非取消异常 (stage=cancel, "
                f"error_type={type(cancel_error).__name__})"
            ) from cancel_error
        else:
            raise AssertionError(
                f"健康探针吞掉了取消信号并返回结果 (stage=cancel, result={result!r})"
            )

        try:
            await asyncio.wait_for(finished.wait(), timeout_seconds)
        except TimeoutError as finalize_timeout:
            raise AssertionError(
                "健康探针取消后收尾块未完成 (stage=finalize)"
            ) from finalize_timeout
    except BaseException as error:
        primary = error
        raise
    finally:
        if not request.done():
            request.cancel()
            try:
                await asyncio.wait_for(
                    asyncio.gather(request, return_exceptions=True), timeout_seconds
                )
            except BaseException as cleanup_error:
                if primary is not None:
                    primary.add_note(
                        f"取消探针收尾等待异常 ({type(cleanup_error).__name__}): {cleanup_error}"
                    )
                else:
                    raise


def _build_health_app_values(infra_database, folder: Path, namespace: str) -> dict:
    """独立构造健康检查应用配置，不与 module 级 infra_app 共用事件循环或调度所有权。"""
    resources, name, _ = infra_database
    values = ConfigFactory.values()
    values["modules"]["enabled"] = ["framework", "system", "infra"]
    values["server"]["reload"] = False
    values["log"]["enable_file_overall"] = False
    values["log"]["console_level"] = "WARNING"
    values["banner"]["enabled"] = False
    models = values["config"]["models"]
    models["database"].update(
        enabled=True,
        health_check_enabled=False,
        dynamic_enabled=True,
        id_strategy="snowflake",
        snowflake_machine_id=HEALTH_APP_SNOWFLAKE_MACHINE_ID,
        sources=[
            dict(
                name="primary",
                url=f"mysql+aiomysql://root@127.0.0.1:{resources['mysql_port']}/{name}?charset=utf8mb4",
                role="primary",
                weight=100,
                pool=None,
                tls=None,
            )
        ],
    )
    models["cache"].update(enabled=True, host="127.0.0.1", port=resources["redis_port"])
    models["security"].update(enabled=True, permission_cache_enabled=True, bizlog_enabled=True)
    values["expression"]["enabled"] = True
    models["data_permission"].update(enabled=True, cache_enabled=True)
    models["protection"].update(enabled=True)
    models["system"].update(
        user_register_enabled=True,
        workload_credential=uuid4().hex + uuid4().hex,
        message_signing_key=uuid4().hex + uuid4().hex,
        refresh_cookie_secure=False,
        allowed_origins=["http://testserver"],
    )
    models["job"].update(
        enabled=True,
        owner_enabled=True,
        poll_seconds=0.05,
        reconciliation_seconds=0.2,
        namespace=namespace + "-job",
    )
    models["mq"].update(
        enabled=True,
        signing_secret=uuid4().hex + uuid4().hex,
        namespace=namespace + "-mq",
    )
    models["websocket"].update(
        enabled=True,
        signing_secret=uuid4().hex + uuid4().hex,
        allowed_origins=["http://testserver"],
        namespace=namespace + "-websocket",
        transport="redis",
    )
    mysqldump = shutil.which("mysqldump", path=resources["mysql_bin"])
    assert mysqldump is not None, (
        f"未在资源清单 mysql_bin ({resources['mysql_bin']}) 中找到 mysqldump"
    )
    models["infra_backup"].update(
        enabled=True,
        executable=mysqldump,
        output_directory=str(folder / "Temp/backups"),
    )
    values["config"]["reload_enabled"] = True
    values["page"]["fetch_all_enabled"] = True
    return values


async def _wait_background_tasks_idle(app, *, timeout_seconds: float = 10.0) -> None:
    """等待当前应用已派发的后台任务排空，避免同循环同步启动阻塞导致在途命令超时。"""
    async with asyncio.timeout(timeout_seconds):
        while app.state.application_context.tasks.active_count > 0 or bool(app.state.job.running):
            await asyncio.sleep(0.02)


def _assert_clean_health_environment(infra_database, *, redis_factory=Redis) -> None:
    """在启动新 health_app 前立即拦截上一条用例残留的任务、线程、机器号与 Redis 租约键。"""
    loop = asyncio.get_running_loop()
    current = asyncio.current_task(loop)
    lingering_tasks = sorted(
        task.get_name()
        for task in asyncio.all_tasks(loop)
        if task is not current and not task.done()
    )
    assert not lingering_tasks, f"上一条用例在模块事件循环留下了未结束后台任务：{lingering_tasks}"

    lingering_threads = [
        thread.name
        for thread in threading.enumerate()
        if thread.name == STANDBY_THREAD_NAME and thread.is_alive()
    ]
    assert not lingering_threads, f"上一条用例留下了未退出备实例线程：{lingering_threads}"

    with SnowflakeUtils._registry_lock:
        lingering_machine_ids = sorted(
            SnowflakeUtils._active_machine_ids
            & {HEALTH_APP_SNOWFLAKE_MACHINE_ID, STANDBY_APP_SNOWFLAKE_MACHINE_ID}
        )
    assert not lingering_machine_ids, f"上一条用例留下了未释放的雪花机器号：{lingering_machine_ids}"

    resources = infra_database[0]
    infra_database.lease.assert_redis_exclusive(0)
    with redis_factory(
        host="127.0.0.1",
        port=resources["redis_port"],
        db=0,
        decode_responses=True,
        socket_timeout=5.0,
        socket_connect_timeout=5.0,
    ) as client:
        verify_live_redis(client, resources, db=0, repo_root=infra_database.lease.repo_root)
        lingering_keys: list[str] = []
        for pattern in _HEALTH_REDIS_PATTERNS:
            lingering_keys.extend(client.scan_iter(match=pattern))
    assert not lingering_keys, (
        f"上一条用例在 Redis 库 0 留下了未回收实例租约或运行键：{sorted(lingering_keys)}"
    )


class _ThreadedAppRunner:
    """在独立工作线程的 asyncio.run 事件循环中运行第二个应用，避免同步扫描阻塞主应用事件循环。"""

    def __init__(
        self,
        app_factory,
        *,
        startup_timeout: float = 120.0,
        shutdown_timeout: float = 30.0,
    ) -> None:
        if startup_timeout <= 0:
            raise ValueError(f"startup_timeout 必须大于 0: {startup_timeout}")
        if shutdown_timeout <= 0:
            raise ValueError(f"shutdown_timeout 必须大于 0: {shutdown_timeout}")
        self._app_factory = app_factory
        self._startup_timeout = startup_timeout
        self._shutdown_timeout = shutdown_timeout
        self._lock = threading.Lock()
        self._ready = threading.Event()
        self._startup_settled = threading.Event()
        self._stop_requested = False
        self._startup_deadline = 0.0
        self._loop: asyncio.AbstractEventLoop | None = None
        self._stop_event: asyncio.Event | None = None
        self._app = None
        self._startup_error: BaseException | None = None
        self._shutdown_error: BaseException | None = None
        self._thread: threading.Thread | None = None

    def _run_thread(self) -> None:
        async def lifecycle() -> None:
            loop = asyncio.get_running_loop()
            stop_event = asyncio.Event()
            with self._lock:
                if self._stop_requested:
                    return
                self._loop = loop
                self._stop_event = stop_event
            try:
                app = self._app_factory()
                with self._lock:
                    if self._stop_requested:
                        return
                remaining = self._startup_deadline - time.monotonic()
                if remaining <= 0:
                    raise TimeoutError(
                        f"备实例冷启动超时 (stage=startup, timeout={self._startup_timeout}s)"
                    )
                lifespan = app.router.lifespan_context(app)
                startup_timer = asyncio.timeout(remaining)
                try:
                    async with startup_timer:
                        await lifespan.__aenter__()
                except TimeoutError as timeout_error:
                    if startup_timer.expired():
                        raise TimeoutError(
                            f"备实例冷启动超时 (stage=startup, timeout={self._startup_timeout}s)"
                        ) from timeout_error
                    raise
                try:
                    with self._lock:
                        if self._stop_requested:
                            return
                        self._app = app
                        self._ready.set()
                        self._startup_settled.set()
                    await stop_event.wait()
                finally:
                    await lifespan.__aexit__(None, None, None)
            finally:
                with self._lock:
                    self._loop = None
                    self._stop_event = None
                    self._app = None

        try:
            asyncio.run(lifecycle())
        except BaseException as error:
            if not self._ready.is_set():
                self._startup_error = error
            else:
                self._shutdown_error = error
        finally:
            self._startup_settled.set()

    def _request_stop(self) -> None:
        with self._lock:
            self._stop_requested = True
            loop = self._loop
            stop_event = self._stop_event
            if loop is not None and stop_event is not None:
                loop.call_soon_threadsafe(stop_event.set)

    async def _join_thread(self, *, stage: str) -> None:
        thread = self._thread
        if thread is None:
            return
        await asyncio.to_thread(thread.join, self._shutdown_timeout)
        if thread.is_alive():
            raise TimeoutError(
                f"备实例工作线程停止超时 (stage={stage}, timeout={self._shutdown_timeout}s)"
            )

    def _attach_worker_errors(self, primary: BaseException) -> None:
        if self._startup_error is not None and self._startup_error is not primary:
            primary.add_note(
                f"备实例启动阶段异常 ({type(self._startup_error).__name__}): {self._startup_error}"
            )
        if self._shutdown_error is not None and self._shutdown_error is not primary:
            primary.add_note(
                f"备实例关闭阶段异常 ({type(self._shutdown_error).__name__}): {self._shutdown_error}"
            )

    async def __aenter__(self):
        self._startup_deadline = time.monotonic() + self._startup_timeout
        self._thread = threading.Thread(
            target=self._run_thread, name=STANDBY_THREAD_NAME, daemon=True
        )
        self._thread.start()
        try:
            settled = await asyncio.to_thread(self._startup_settled.wait, self._startup_timeout)
        except BaseException as error:
            self._request_stop()
            try:
                await self._join_thread(stage="startup_cancelled")
            except BaseException as join_error:
                error.add_note(
                    f"启动中止后等待备实例线程退出异常 ({type(join_error).__name__}): {join_error}"
                )
            self._attach_worker_errors(error)
            raise

        if not settled:
            self._request_stop()
            timeout_error = TimeoutError(
                f"备实例冷启动超时 (stage=startup, timeout={self._startup_timeout}s)"
            )
            try:
                await self._join_thread(stage="startup_timeout")
            except BaseException as join_error:
                timeout_error.add_note(
                    f"启动超时后等待备实例线程退出异常 ({type(join_error).__name__}): {join_error}"
                )
            self._attach_worker_errors(timeout_error)
            raise timeout_error

        if not self._ready.is_set():
            try:
                await self._join_thread(stage="startup_failed")
            except BaseException as join_error:
                if self._startup_error is not None:
                    self._startup_error.add_note(
                        f"启动失败后等待备实例线程退出异常 ({type(join_error).__name__}): "
                        f"{join_error}"
                    )
                else:
                    raise
            if self._startup_error is not None:
                raise self._startup_error
            raise RuntimeError("备实例工作线程在就绪前退出")

        return self

    async def call(self, coro_factory, *, timeout_seconds: float = 15.0):
        if timeout_seconds <= 0:
            raise ValueError(f"timeout_seconds 必须大于 0: {timeout_seconds}")
        with self._lock:
            if (
                not self._ready.is_set()
                or self._stop_requested
                or self._loop is None
                or self._app is None
            ):
                raise RuntimeError("备实例事件循环未就绪或已开始关闭")
            loop = self._loop
            app = self._app

            async def _invoke():
                return await coro_factory(app)

            coro = _invoke()
            try:
                future = asyncio.run_coroutine_threadsafe(coro, loop)
            except BaseException:
                coro.close()
                raise
        try:
            async with asyncio.timeout(timeout_seconds):
                return await asyncio.wrap_future(future)
        except BaseException:
            future.cancel()
            raise

    async def __aexit__(self, exc_type, exc, tb):
        self._request_stop()
        try:
            await self._join_thread(stage="shutdown")
        except BaseException as join_error:
            if exc is not None:
                exc.add_note(f"备实例线程退出异常 ({type(join_error).__name__}): {join_error}")
                return False
            raise
        if self._shutdown_error is not None:
            if exc is not None:
                exc.add_note(
                    f"备实例关闭二次异常 ({type(self._shutdown_error).__name__}): "
                    f"{self._shutdown_error}"
                )
                return False
            raise self._shutdown_error
        return False


async def _inspect_job_runtime(app) -> dict[str, object]:
    """在应用所属事件循环内检查健康状态并读取 Job 选主与 Redis 租约快照。"""
    response = await health(app)
    assert response.status_code == 200, response.text
    assert response.json()["data"]["components"]["job"] == "ready"
    runtime = app.state.job
    lease = runtime.lease
    assert lease is not None
    with runtime.application.execution():
        client = runtime.cache.get_client(runtime.settings.owner_key())
        redis_owner_token = await client.get(lease.key)
    return {
        "owner": bool(runtime.owner),
        "lease_valid": bool(lease.is_valid),
        "lease_key": lease.key,
        "owner_token": lease.owner_token,
        "redis_owner_token": redis_owner_token,
    }


@pytest_asyncio.fixture(loop_scope="module")
async def health_app(infra_database, tmp_path_factory):
    _assert_clean_health_environment(infra_database)
    namespace = "health-" + uuid4().hex
    folder = tmp_path_factory.mktemp("health-config")
    values = _build_health_app_values(infra_database, folder, namespace)
    (folder / "application.yaml").write_text(
        yaml.safe_dump(values, allow_unicode=True), encoding="utf-8"
    )
    app = StarterServer.create_app(base_dir=folder, app_env="dev", environ={})
    resources, name, _ = infra_database
    bind_application_database(app, owned_mysql_checkout(resources, name))
    primary: BaseException | None = None
    try:
        async with _preserve_primary_cause(app.router.lifespan_context(app)):
            await wait_ready(app)
            yield app
    except BaseException as error:
        primary = error
        raise
    finally:
        try:
            _cleanup_health_redis_namespace(infra_database, namespace)
        except BaseException as cleanup_error:
            if primary is not None:
                primary.add_note(
                    f"健康命名空间 Redis 清理异常 ({type(cleanup_error).__name__}): {cleanup_error}"
                )
            else:
                raise


async def health(app):
    async with AsyncClient(
        transport=ASGITransport(app=app), base_url="http://testserver"
    ) as client:
        return await client.get("/health")


async def wait_ready(app):
    last_status: int | None = None
    last_components: dict[str, str] | None = None
    try:
        async with asyncio.timeout(6):
            while True:
                response = await health(app)
                last_status = response.status_code
                if last_status == 200:
                    return
                payload = response.json()
                if (
                    isinstance(payload, dict)
                    and "data" in payload
                    and isinstance(payload["data"], dict)
                ):
                    data = payload["data"]
                    if "components" in data and isinstance(data["components"], dict):
                        last_components = data["components"]
                await asyncio.sleep(0.03)
    except TimeoutError as error:
        raise TimeoutError(
            f"health_app 就绪等待超时 (stage=setup.wait_ready, "
            f"last_status={last_status}, components={last_components})"
        ) from error


async def test_enabled_components_are_required_and_healthy(health_app):
    response = await health(health_app)
    assert response.status_code == 200
    assert response.json()["data"]["components"] == dict.fromkeys(
        ("bootstrap", "database", "cache", "job", "mq", "websocket"), "ready"
    )


@pytest.mark.parametrize("component", ["database", "cache", "job", "mq", "websocket"])
async def test_enabled_missing_runtime_is_unhealthy(health_app, monkeypatch, component):
    with monkeypatch.context() as patch:
        patch.setattr(health_app.state, component, None)
        response = await health(health_app)
        assert response.status_code == 503
        assert response.json()["data"]["components"][component] == "not_ready"
    restored = await health(health_app)
    assert restored.status_code == 200, restored.text


@pytest.mark.parametrize("task_name", ["_loop_task", "_renew_task"])
async def test_job_background_task_exit_is_unhealthy(health_app, task_name):
    runtime = health_app.state.job
    task = getattr(runtime, task_name)
    task.cancel()
    await asyncio.gather(task, return_exceptions=True)
    try:
        response = await health(health_app)
        assert response.status_code == 503
        assert response.json()["data"]["components"]["job"] == "not_ready"
    finally:
        if task_name == "_loop_task":
            coro = runtime._loop()
            name = "job-owner-loop"
        else:
            coro = runtime._renew(runtime.lease)
            name = "job-owner-renew"
        setattr(runtime, task_name, asyncio.create_task(coro, context=Context(), name=name))
    restored = await health(health_app)
    assert restored.status_code == 200, restored.text


async def test_paused_scheduler_is_unhealthy(health_app):
    runtime = health_app.state.job
    runtime.scheduler.pause()
    try:
        response = await health(health_app)
        assert response.status_code == 503
        assert response.json()["data"]["components"]["job"] == "not_ready"
    finally:
        runtime.scheduler.resume()
    restored = await health(health_app)
    assert restored.status_code == 200, restored.text


async def test_job_standby_and_owner_are_both_healthy(health_app, infra_database):
    """在独立线程事件循环启动第二个应用，等待选主收敛并校验一主一备及 Redis 租约。"""
    await _wait_background_tasks_idle(health_app)
    resources, name, _ = infra_database

    def create_standby():
        app = StarterServer.create_app(
            base_dir=health_app.state.bootstrap.base_dir,
            environ={"DATABASE_SNOWFLAKE_MACHINE_ID": str(STANDBY_APP_SNOWFLAKE_MACHINE_ID)},
        )
        bind_application_database(app, owned_mysql_checkout(resources, name))
        return app

    async with _ThreadedAppRunner(create_standby) as standby_runner:
        await wait_ready(health_app)
        await standby_runner.call(wait_ready, timeout_seconds=15.0)
        primary_state = await _inspect_job_runtime(health_app)
        standby_state = await standby_runner.call(_inspect_job_runtime, timeout_seconds=15.0)
        states = (primary_state, standby_state)
        assert sum(bool(item["owner"]) for item in states) == 1, states
        owner = next(item for item in states if item["owner"])
        standby = next(item for item in states if not item["owner"])
        assert owner["lease_valid"] and not standby["lease_valid"], states
        assert owner["lease_key"] == standby["lease_key"], states
        assert owner["redis_owner_token"] == owner["owner_token"], states
        await _wait_background_tasks_idle(health_app)
        await standby_runner.call(_wait_background_tasks_idle, timeout_seconds=15.0)


async def test_mq_consumer_exit_and_hold_are_unhealthy(health_app):
    runtime = health_app.state.mq
    key, actor = next(iter(runtime.actors.items()))
    handler = next(item for item in runtime.registry.active() if item.__mq_consumer__.key == key)
    actor.cancel()
    await asyncio.gather(actor, return_exceptions=True)
    try:
        response = await health(health_app)
        assert response.status_code == 503
        assert response.json()["data"]["components"]["mq"] == "not_ready"
    finally:
        runtime.actors[key] = asyncio.create_task(runtime._consume(handler), context=Context())
    runtime.paused.add(key)
    try:
        assert (await health(health_app)).json()["data"]["components"]["mq"] == "not_ready"
    finally:
        runtime.paused.remove(key)
        # HOLD 是永久停止语义，测试恢复时重新启动这个本轮接收循环。
        runtime.actors[key].cancel()
        await asyncio.gather(runtime.actors[key], return_exceptions=True)
        runtime.actors[key] = asyncio.create_task(runtime._consume(handler), context=Context())
    await wait_ready(health_app)


@pytest.mark.parametrize("task_name", ["_heartbeat", "_lease", "transport"])
async def test_websocket_background_exit_is_unhealthy(health_app, task_name):
    runtime = health_app.state.websocket
    owner = runtime.transport if task_name == "transport" else runtime
    attribute = "task" if task_name == "transport" else task_name
    task = getattr(owner, attribute)
    task.cancel()
    await asyncio.gather(task, return_exceptions=True)
    try:
        response = await health(health_app)
        assert response.status_code == 503
        assert response.json()["data"]["components"]["websocket"] == "not_ready"
    finally:
        if task_name == "transport":
            await owner.open()
        else:
            callback = runtime._heartbeats if task_name == "_heartbeat" else runtime._renew
            setattr(owner, attribute, asyncio.create_task(callback(), context=Context()))
    restored = await health(health_app)
    assert restored.status_code == 200, restored.text


async def test_redis_timeout_is_bounded_and_recovers_without_messages(health_app, monkeypatch):
    with health_app.state.application_context.execution():
        client = health_app.state.cache.get_default_client()
    monkeypatch.setattr(ApplicationHealth, "PROBE_TIMEOUT_SECONDS", 0.15)
    await client.client_pause(800, "ALL")
    started = time.monotonic()
    response = await health(health_app)
    assert response.status_code == 503
    assert response.json()["data"]["components"]["cache"] == "not_ready"
    assert response.json()["data"]["components"]["mq"] == "not_ready"
    assert time.monotonic() - started < 0.7
    await client.ping()
    async with asyncio.timeout(5):
        while (await health(health_app)).status_code != 200:
            await asyncio.sleep(0.03)


async def test_websocket_lost_lease_is_unhealthy_even_with_live_broadcast(health_app):
    runtime = health_app.state.websocket
    await runtime.online.client.delete(runtime.online.instance_key)
    try:
        await asyncio.wait_for(asyncio.shield(runtime._lease), 6)
        assert runtime.transport.is_ready
        response = await health(health_app)
        assert response.status_code == 503
        assert response.json()["data"]["components"]["websocket"] == "not_ready"
    finally:
        await runtime.online.open()
        runtime._lease = asyncio.create_task(runtime._renew(), context=Context())
    await wait_ready(health_app)


async def test_shutdown_during_probe_cannot_report_ready(health_app, monkeypatch):
    entered, release = asyncio.Event(), asyncio.Event()
    original = health_app.state.cache.check_health

    async def blocked():
        entered.set()
        await release.wait()
        return await original()

    with monkeypatch.context() as patch:
        patch.setattr(health_app.state.cache, "check_health", blocked)
        request = asyncio.create_task(health(health_app))
        await asyncio.wait_for(entered.wait(), 2)
        patch.setattr(health_app.state.bootstrap, "ready", False)
        release.set()
        response = await request
        assert response.status_code == 503
        assert response.json()["data"]["components"]["bootstrap"] == "not_ready"


async def test_probe_cancellation_is_not_swallowed(health_app, monkeypatch):
    entered = asyncio.Event()
    finished = asyncio.Event()

    async def blocked():
        entered.set()
        try:
            await asyncio.Event().wait()
        finally:
            finished.set()

    monkeypatch.setattr(health_app.state.cache, "check_health", blocked)
    await _assert_probe_cancellation_preserves_primary_cause(
        lambda: health(health_app), entered, finished
    )


@pytest.mark.unit
async def test_application_health_probe_cancellation_propagates_and_runs_finally():
    """真实 ApplicationHealth.check 传播 CancelledError 并完成收尾，仅把普通异常转为未就绪。"""
    from framework.starter_cache.config.cache_settings import CacheSettings
    from framework.starter_mq.config.mq_settings import MQSettings

    entered = asyncio.Event()
    finished = asyncio.Event()
    warnings: list[tuple[object, ...]] = []

    async def blocked_cache_probe():
        entered.set()
        try:
            await asyncio.Event().wait()
        finally:
            finished.set()

    async def healthy_mq_probe():
        return True

    config_map = {
        CacheSettings: SimpleNamespace(enabled=True),
        MQSettings: SimpleNamespace(enabled=True),
    }
    state = SimpleNamespace(
        web_routes=SimpleNamespace(published=True),
        database=None,
        cache=SimpleNamespace(is_ready=True, check_health=blocked_cache_probe),
        job=None,
        mq=SimpleNamespace(is_ready=True, check_health=healthy_mq_probe),
        websocket=None,
    )
    ctx = SimpleNamespace(
        ready=True,
        app=SimpleNamespace(state=state),
        definitions=SimpleNamespace(
            configuration=SimpleNamespace(
                model_classes=tuple(config_map.keys()),
                get_config=lambda model: config_map[model],
            )
        ),
        logger=SimpleNamespace(warning=lambda *args: warnings.append(args)),
    )

    await _assert_probe_cancellation_preserves_primary_cause(
        lambda: ApplicationHealth.check(ctx), entered, finished
    )
    assert warnings == []

    async def failing_cache_probe():
        raise RuntimeError("redis unreachable")

    state.cache = SimpleNamespace(is_ready=True, check_health=failing_cache_probe)
    components = await ApplicationHealth.check(ctx)
    assert components == {"bootstrap": True, "cache": False, "mq": True}
    assert len(warnings) == 1


@pytest.mark.unit
async def test_probe_cancellation_and_lifespan_helpers_preserve_primary_cause():
    """验证进入前崩溃、取消被吞与收尾二次异常均明确定位阶段并保留首因。"""
    entered = asyncio.Event()
    finished = asyncio.Event()

    async def crash_before_enter():
        raise RuntimeError("early setup failure")

    with pytest.raises(AssertionError, match="stage=enter") as enter_fail:
        await _assert_probe_cancellation_preserves_primary_cause(
            crash_before_enter, entered, finished, timeout_seconds=0.5
        )
    assert isinstance(enter_fail.value.__cause__, RuntimeError)
    assert str(enter_fail.value.__cause__) == "early setup failure"

    entered_swallow = asyncio.Event()
    finished_swallow = asyncio.Event()

    async def swallow_cancellation():
        entered_swallow.set()
        try:
            await asyncio.Event().wait()
        except asyncio.CancelledError:
            finished_swallow.set()
            return 503

    with pytest.raises(AssertionError, match="stage=cancel"):
        await _assert_probe_cancellation_preserves_primary_cause(
            swallow_cancellation, entered_swallow, finished_swallow, timeout_seconds=0.5
        )

    class FailingTeardownContext:
        async def __aenter__(self):
            return "resource"

        async def __aexit__(self, exc_type, exc, tb):
            raise OSError("secondary teardown boom")

    with pytest.raises(ValueError, match="primary failure") as preserved:
        async with _preserve_primary_cause(FailingTeardownContext()):
            raise ValueError("primary failure")
    assert any("secondary teardown boom" in note for note in preserved.value.__notes__)

    outer_entered = asyncio.Event()
    cancel_arrived = asyncio.Event()
    allow_finish = asyncio.Event()
    outer_finished = asyncio.Event()

    async def slow_cancel_probe():
        outer_entered.set()
        try:
            await asyncio.Event().wait()
        finally:
            try:
                cancel_arrived.set()
                await allow_finish.wait()
            finally:
                outer_finished.set()

    outer_task = asyncio.create_task(
        _assert_probe_cancellation_preserves_primary_cause(
            slow_cancel_probe, outer_entered, outer_finished, timeout_seconds=2.0
        )
    )
    await asyncio.wait_for(cancel_arrived.wait(), 2.0)
    outer_task.cancel()
    allow_finish.set()
    with pytest.raises(asyncio.CancelledError):
        await asyncio.wait_for(outer_task, 2.0)
    assert outer_finished.is_set()


@pytest.mark.unit
async def test_health_app_assigns_distinct_snowflake_machine_ids(tmp_path):
    """health_app 不再挂载 infra_app，且独立配置与备实例雪花机器号均有效且不冲突。"""
    from framework.starter_config.provider.bootstrap_config_provider import BootstrapConfigProvider
    from framework.starter_config.public import ConfigProvider
    from framework.starter_database.config.database_settings import DatabaseSettings
    from framework.starter_job.config.job_settings import JobSettings
    from framework.starter_mq.config.mq_settings import MQSettings
    from framework.starter_websocket.config.websocket_settings import WebSocketSettings
    from framework.starter_websocket.definitions.enums.socket_transport import SocketTransport

    assert "infra_app" not in inspect.signature(health_app.__wrapped__).parameters
    assert len({923, HEALTH_APP_SNOWFLAKE_MACHINE_ID, STANDBY_APP_SNOWFLAKE_MACHINE_ID}) == 3

    bin_dir = tmp_path / "mysql-bin"
    bin_dir.mkdir()
    fake_mysqldump = bin_dir / ("mysqldump.exe" if shutil.which("cmd") else "mysqldump")
    fake_mysqldump.write_text("", encoding="utf-8")
    fake_mysqldump.chmod(0o755)
    fake_database = (
        {"mysql_port": 33199, "redis_port": 6399, "mysql_bin": str(bin_dir)},
        "infra_unit_db",
        None,
    )
    folder = tmp_path / "health-cfg"
    folder.mkdir()
    values = _build_health_app_values(fake_database, folder, "health-unit")
    (folder / "application.yaml").write_text(
        yaml.safe_dump(values, allow_unicode=True), encoding="utf-8"
    )

    bootstrap = BootstrapConfigProvider.load(
        folder,
        environ={"DATABASE_SNOWFLAKE_MACHINE_ID": str(STANDBY_APP_SNOWFLAKE_MACHINE_ID)},
    )
    provider = ConfigProvider(
        bootstrap, (DatabaseSettings, JobSettings, MQSettings, WebSocketSettings)
    )
    try:
        assert (
            provider.get_config(DatabaseSettings).snowflake_machine_id
            == STANDBY_APP_SNOWFLAKE_MACHINE_ID
        )
        assert provider.get_config(JobSettings).namespace == "health-unit-job"
        assert provider.get_config(MQSettings).namespace == "health-unit-mq"
        ws_settings = provider.get_config(WebSocketSettings)
        assert ws_settings.namespace == "health-unit-websocket"
        assert ws_settings.transport is SocketTransport.REDIS
    finally:
        provider.close()


@pytest.mark.unit
async def test_job_renew_task_restart_passes_active_lease():
    """JobRuntime._renew 需要绑定当前租约参数，取消并按真实签名重建续租任务应正常停止。"""
    from framework.starter_job.core.job_runtime import JobRuntime

    params = list(inspect.signature(JobRuntime._renew).parameters)
    assert params == ["self", "lease"]

    lease = SimpleNamespace(renew=lambda: None)
    stub = SimpleNamespace(
        lease=lease,
        _renew_stop=asyncio.Event(),
        settings=SimpleNamespace(owner_renew_seconds=60.0),
    )
    task = asyncio.create_task(
        JobRuntime._renew(stub, stub.lease), context=Context(), name="job-owner-renew"
    )
    await asyncio.sleep(0)
    assert not task.done()
    task.cancel()
    await asyncio.gather(task, return_exceptions=True)
    assert task.cancelled()

    restarted = asyncio.create_task(
        JobRuntime._renew(stub, stub.lease), context=Context(), name="job-owner-renew"
    )
    await asyncio.sleep(0)
    assert not restarted.done()
    stub._renew_stop.set()
    await asyncio.wait_for(restarted, 2.0)


@pytest.mark.unit
async def test_threaded_app_runner_prevents_websocket_lease_expiry_during_sync_startup():
    """同循环同步启动超过 WebSocket 租约会令 _lease 永久退出；改在独立线程循环运行则持续续租。"""
    from unittest.mock import AsyncMock

    from framework.starter_di.context.application_state_enum import ApplicationStateEnum
    from framework.starter_websocket.core.online_registry import OnlineRegistry
    from framework.starter_websocket.core.websocket_runtime import WebSocketRuntime
    from framework.starter_websocket.definitions.enums.socket_transport import SocketTransport

    async def build_ws_runtime():
        fake_redis = SimpleNamespace(
            set=AsyncMock(return_value=True),
            zadd=AsyncMock(return_value=1),
            eval=AsyncMock(return_value=1),
        )
        settings = SimpleNamespace(
            transport=SocketTransport.REDIS,
            instance_lease_seconds=0.3,
            instance_renew_seconds=0.05,
            command_timeout_seconds=0.2,
            authorization_refresh_seconds=10.0,
            max_connections=100,
            online_query_limit=100,
            cache_key=lambda: "ws",
            namespace="unit-ws",
        )
        runtime = WebSocketRuntime.__new__(WebSocketRuntime)
        runtime.settings = settings
        runtime.application = SimpleNamespace(
            state=ApplicationStateEnum.READY, wait_until_ready=AsyncMock(return_value=None)
        )
        runtime.instance = "ws-unit-1"
        runtime.connections = {}
        runtime.errors = []
        runtime.phase = "ready"
        runtime._quiesce_task = None
        runtime._close_task = None
        runtime.online = OnlineRegistry(runtime, fake_redis, "websocket:unit-ws")
        runtime.transport = SimpleNamespace(is_ready=True)
        await runtime.online.open()
        runtime._lease = asyncio.create_task(runtime._renew(), name="websocket-instance")
        runtime._heartbeat = asyncio.create_task(
            asyncio.Event().wait(), name="websocket-heartbeats"
        )
        await asyncio.sleep(0.01)
        return runtime

    async def stop_ws_runtime(runtime):
        runtime.phase = "closed"
        for task in (runtime._lease, runtime._heartbeat):
            task.cancel()
        await asyncio.gather(runtime._lease, runtime._heartbeat, return_exceptions=True)

    @asynccontextmanager
    async def blocking_lifespan(_app):
        time.sleep(0.35)
        yield

    def make_blocking_app():
        return SimpleNamespace(router=SimpleNamespace(lifespan_context=blocking_lifespan))

    # 反例：同事件循环同步阻塞超过 instance_lease_seconds 时，WebSocket 租约永久失效。
    same_loop_ws = await build_ws_runtime()
    try:
        async with blocking_lifespan(None):
            await asyncio.sleep(0.05)
        assert same_loop_ws._lease.done()
        assert not same_loop_ws.online.valid
        assert not same_loop_ws.is_ready
        assert [type(error).__name__ for error in same_loop_ws.errors] == ["WebSocketException"]
    finally:
        await stop_ws_runtime(same_loop_ws)

    # 正例：通过 _ThreadedAppRunner 在独立线程事件循环运行，主循环持续续租保持就绪。
    isolated_ws = await build_ws_runtime()
    main_loop = asyncio.get_running_loop()
    try:
        async with _ThreadedAppRunner(
            make_blocking_app, startup_timeout=5.0, shutdown_timeout=5.0
        ) as runner:
            worker_loop = await runner.call(
                lambda _app: asyncio.sleep(0, result=asyncio.get_running_loop()),
                timeout_seconds=5.0,
            )
            assert worker_loop is not main_loop
            assert not isolated_ws._lease.done()
            assert isolated_ws.online.valid
            assert isolated_ws.is_ready
            assert isolated_ws.errors == []
    finally:
        await stop_ws_runtime(isolated_ws)

    @asynccontextmanager
    async def failing_shutdown_lifespan(_app):
        try:
            yield
        finally:
            raise OSError("standby teardown boom")

    with pytest.raises(ValueError, match="primary body error") as preserved:
        async with _ThreadedAppRunner(
            lambda: SimpleNamespace(
                router=SimpleNamespace(lifespan_context=failing_shutdown_lifespan)
            ),
            startup_timeout=5.0,
            shutdown_timeout=5.0,
        ):
            raise ValueError("primary body error")
    assert any("standby teardown boom" in note for note in preserved.value.__notes__)


@pytest.mark.unit
async def test_threaded_app_runner_handles_startup_call_and_shutdown_failures(caplog):
    """验证启动抛错、启动卡住、调用超时/取消与停止抛错均原样传播、线程退出且无任务残留。"""
    import gc
    import logging

    unraisable_events: list[object] = []
    previous_unraisablehook = sys.unraisablehook

    def record_unraisable(args) -> None:
        unraisable_events.append(args)
        previous_unraisablehook(args)

    sys.unraisablehook = record_unraisable
    try:
        with caplog.at_level(logging.ERROR, logger="asyncio"):
            # 1a. app_factory 立即抛错：即时透传原始异常、未标记就绪且线程已退出。
            factory_boom = RuntimeError("boom in app_factory")

            def failing_factory():
                raise factory_boom

            started = time.monotonic()
            factory_runner = _ThreadedAppRunner(
                failing_factory, startup_timeout=5.0, shutdown_timeout=5.0
            )
            with pytest.raises(RuntimeError) as factory_exc:
                async with factory_runner:
                    pass
            assert factory_exc.value is factory_boom
            assert time.monotonic() - started < 1.5
            assert not factory_runner._ready.is_set()
            assert factory_runner._thread is not None and not factory_runner._thread.is_alive()
            assert factory_runner._loop is None

            # 1b. lifespan.__aenter__ 抛错：原样带回异常、不调用 __aexit__、asyncio.run 排空残留任务。
            enter_boom = ValueError("boom in lifespan startup")
            lifespan_teardown_called = threading.Event()
            startup_bg_tasks: list[asyncio.Task] = []

            class FailingEnterLifespan:
                async def __aenter__(self):
                    bg_started = asyncio.Event()

                    async def pending_bg():
                        bg_started.set()
                        await asyncio.Event().wait()

                    startup_bg_tasks.append(
                        asyncio.create_task(pending_bg(), name="startup-residual-task")
                    )
                    await asyncio.wait_for(bg_started.wait(), 2.0)
                    raise enter_boom

                async def __aexit__(self, exc_type, exc, tb):
                    lifespan_teardown_called.set()
                    return False

            enter_runner = _ThreadedAppRunner(
                lambda: SimpleNamespace(
                    router=SimpleNamespace(lifespan_context=lambda _app: FailingEnterLifespan())
                ),
                startup_timeout=5.0,
                shutdown_timeout=5.0,
            )
            started = time.monotonic()
            with pytest.raises(ValueError) as enter_exc:
                async with enter_runner:
                    pass
            assert enter_exc.value is enter_boom
            assert time.monotonic() - started < 1.5
            assert not lifespan_teardown_called.is_set()
            assert len(startup_bg_tasks) == 1
            assert startup_bg_tasks[0].done() and startup_bg_tasks[0].cancelled()
            assert not enter_runner._ready.is_set()
            assert enter_runner._thread is not None and not enter_runner._thread.is_alive()
            assert enter_runner._loop is None

            # 1c. lifespan.__aenter__ 自身抛出内部 TimeoutError 时原样保留，不得覆盖为冷启动超时。
            inner_timeout = TimeoutError("inner db connect timeout")

            class InnerTimeoutLifespan:
                async def __aenter__(self):
                    raise inner_timeout

                async def __aexit__(self, exc_type, exc, tb):
                    return False

            inner_timeout_runner = _ThreadedAppRunner(
                lambda: SimpleNamespace(
                    router=SimpleNamespace(lifespan_context=lambda _app: InnerTimeoutLifespan())
                ),
                startup_timeout=5.0,
                shutdown_timeout=5.0,
            )
            with pytest.raises(TimeoutError) as inner_timeout_exc:
                async with inner_timeout_runner:
                    pass
            assert inner_timeout_exc.value is inner_timeout
            assert not inner_timeout_runner._ready.is_set()
            assert (
                inner_timeout_runner._thread is not None
                and not inner_timeout_runner._thread.is_alive()
            )

            # 2a. 异步启动卡住：工作循环内启动超时生效，原任务与派生后台任务均取消排空且线程退出。
            startup_entered = threading.Event()
            startup_cancelled = threading.Event()
            hanging_bg_tasks: list[asyncio.Task] = []

            class HangingStartupLifespan:
                async def __aenter__(self):
                    bg_started = asyncio.Event()

                    async def pending_bg():
                        bg_started.set()
                        await asyncio.Event().wait()

                    hanging_bg_tasks.append(
                        asyncio.create_task(pending_bg(), name="hanging-startup-bg")
                    )
                    await asyncio.wait_for(bg_started.wait(), 2.0)
                    startup_entered.set()
                    try:
                        await asyncio.Event().wait()
                    except asyncio.CancelledError:
                        startup_cancelled.set()
                        raise

                async def __aexit__(self, exc_type, exc, tb):
                    return False

            def make_hanging_startup_app():
                # 线程与工作循环就绪后再收紧启动截止时间，避免单测与线程创建耗时竞态。
                hanging_runner._startup_deadline = time.monotonic() + 0.2
                return SimpleNamespace(
                    router=SimpleNamespace(lifespan_context=lambda _app: HangingStartupLifespan())
                )

            hanging_runner = _ThreadedAppRunner(
                make_hanging_startup_app,
                startup_timeout=5.0,
                shutdown_timeout=5.0,
            )
            started = time.monotonic()
            with pytest.raises(TimeoutError, match=r"stage=startup.*5\.0"):
                async with hanging_runner:
                    pass
            assert time.monotonic() - started < 2.0
            assert startup_entered.is_set()
            assert startup_cancelled.is_set()
            assert len(hanging_bg_tasks) == 1
            assert hanging_bg_tasks[0].done() and hanging_bg_tasks[0].cancelled()
            assert not hanging_runner._ready.is_set()
            assert hanging_runner._thread is not None and not hanging_runner._thread.is_alive()
            assert hanging_runner._loop is None

            # 2b. 同步启动超时后结束：不得跨线程打断随后进入的 lifespan.__aexit__，清理必须完整结束。
            sync_started = threading.Event()
            release_sync = threading.Event()
            teardown_started = threading.Event()
            teardown_cancelled = threading.Event()
            teardown_finished = threading.Event()

            @asynccontextmanager
            async def slow_sync_startup_lifespan(_app):
                sync_started.set()
                release_sync.wait(timeout=5.0)
                try:
                    yield
                finally:
                    teardown_started.set()
                    try:
                        await asyncio.sleep(0)
                    except asyncio.CancelledError:
                        teardown_cancelled.set()
                        raise
                    teardown_finished.set()

            class TimedOutAfterSyncEnteredEvent(threading.Event):
                def wait(self, timeout=None):
                    assert sync_started.wait(timeout=5.0)
                    return False

            sync_runner = _ThreadedAppRunner(
                lambda: SimpleNamespace(
                    router=SimpleNamespace(lifespan_context=slow_sync_startup_lifespan)
                ),
                startup_timeout=5.0,
                shutdown_timeout=5.0,
            )
            sync_runner._startup_settled = TimedOutAfterSyncEnteredEvent()
            original_request_stop = sync_runner._request_stop

            def stop_then_release_sync() -> None:
                original_request_stop()
                release_sync.set()

            sync_runner._request_stop = stop_then_release_sync
            with pytest.raises(TimeoutError, match=r"stage=startup.*5\.0"):
                async with sync_runner:
                    pass
            assert sync_started.is_set()
            assert teardown_started.is_set()
            assert not teardown_cancelled.is_set()
            assert teardown_finished.is_set()
            assert not sync_runner._ready.is_set()
            assert sync_runner._thread is not None and not sync_runner._thread.is_alive()
            assert sync_runner._loop is None

            # 2c. 外层在 lifecycle 启动前取消 __aenter__：确定性跳过 lifespan 并退出线程。
            pre_cancel_thread_started = threading.Event()
            pre_cancel_gate = threading.Event()
            pre_cancel_entered = threading.Event()

            @asynccontextmanager
            async def pre_cancel_lifespan(_app):
                pre_cancel_entered.set()
                yield

            pre_cancel_runner = _ThreadedAppRunner(
                lambda: SimpleNamespace(
                    router=SimpleNamespace(lifespan_context=pre_cancel_lifespan)
                ),
                startup_timeout=5.0,
                shutdown_timeout=5.0,
            )
            original_pre_cancel_run = pre_cancel_runner._run_thread
            original_pre_cancel_stop = pre_cancel_runner._request_stop

            def gated_pre_cancel_run() -> None:
                pre_cancel_thread_started.set()
                pre_cancel_gate.wait(timeout=5.0)
                original_pre_cancel_run()

            def stop_then_open_pre_cancel_gate() -> None:
                original_pre_cancel_stop()
                pre_cancel_gate.set()

            pre_cancel_runner._run_thread = gated_pre_cancel_run
            pre_cancel_runner._request_stop = stop_then_open_pre_cancel_gate
            enter_task = asyncio.create_task(pre_cancel_runner.__aenter__())
            assert await asyncio.to_thread(pre_cancel_thread_started.wait, 2.0)
            enter_task.cancel()
            with pytest.raises(asyncio.CancelledError):
                await asyncio.wait_for(enter_task, 5.0)
            assert not pre_cancel_entered.is_set()
            assert not pre_cancel_runner._ready.is_set()
            assert (
                pre_cancel_runner._thread is not None and not pre_cancel_runner._thread.is_alive()
            )
            assert pre_cancel_runner._loop is None

            # 2d. 停止时线程超过总时限未退出：直接报错并写明阶段与时限，不得静默遗留。
            unblock_shutdown = threading.Event()

            @asynccontextmanager
            async def hanging_shutdown_lifespan(_app):
                try:
                    yield
                finally:
                    unblock_shutdown.wait(timeout=5.0)

            hanging_shutdown_runner = _ThreadedAppRunner(
                lambda: SimpleNamespace(
                    router=SimpleNamespace(lifespan_context=hanging_shutdown_lifespan)
                ),
                startup_timeout=5.0,
                shutdown_timeout=0.15,
            )
            try:
                with pytest.raises(TimeoutError, match=r"stage=shutdown.*0\.15"):
                    async with hanging_shutdown_runner:
                        pass
            finally:
                unblock_shutdown.set()
                if hanging_shutdown_runner._thread is not None:
                    hanging_shutdown_runner._thread.join(timeout=5.0)
                    assert not hanging_shutdown_runner._thread.is_alive()

            # 3. call() 超时、外层取消、业务异常透传及退出时由 asyncio.run 排空剩余任务。
            @asynccontextmanager
            async def noop_lifespan(_app):
                yield

            worker_tasks: list[asyncio.Task] = []
            timeout_call_cancelled = threading.Event()
            cancel_call_entered = threading.Event()
            cancel_call_observed = threading.Event()
            bg_task_entered = threading.Event()

            async def hanging_call(_app):
                current = asyncio.current_task()
                assert current is not None
                worker_tasks.append(current)
                try:
                    await asyncio.Event().wait()
                except asyncio.CancelledError:
                    timeout_call_cancelled.set()
                    raise

            async def cancellable_call(_app):
                current = asyncio.current_task()
                assert current is not None
                worker_tasks.append(current)
                cancel_call_entered.set()
                try:
                    await asyncio.Event().wait()
                except asyncio.CancelledError:
                    cancel_call_observed.set()
                    raise

            async def spawn_residual_worker_task(_app):
                bg_started = asyncio.Event()

                async def residual_worker():
                    bg_started.set()
                    bg_task_entered.set()
                    await asyncio.Event().wait()

                worker_tasks.append(asyncio.create_task(residual_worker(), name="residual-worker"))
                await asyncio.wait_for(bg_started.wait(), 2.0)

            async def failing_call(_app):
                raise KeyError("worker call error")

            call_runner = _ThreadedAppRunner(
                lambda: SimpleNamespace(router=SimpleNamespace(lifespan_context=noop_lifespan)),
                startup_timeout=5.0,
                shutdown_timeout=5.0,
            )
            async with call_runner as runner:
                with pytest.raises(TimeoutError):
                    await runner.call(hanging_call, timeout_seconds=0.1)
                assert await asyncio.to_thread(timeout_call_cancelled.wait, 2.0)

                caller_task = asyncio.create_task(
                    runner.call(cancellable_call, timeout_seconds=5.0)
                )
                assert await asyncio.to_thread(cancel_call_entered.wait, 2.0)
                caller_task.cancel()
                with pytest.raises(asyncio.CancelledError):
                    await asyncio.wait_for(caller_task, 2.0)
                assert await asyncio.to_thread(cancel_call_observed.wait, 2.0)

                with pytest.raises(KeyError, match="worker call error"):
                    await runner.call(failing_call, timeout_seconds=2.0)

                await runner.call(spawn_residual_worker_task, timeout_seconds=2.0)
                assert await asyncio.to_thread(bg_task_entered.wait, 2.0)

            assert call_runner._thread is not None and not call_runner._thread.is_alive()
            assert call_runner._loop is None
            assert len(worker_tasks) == 3
            assert all(task.done() and task.cancelled() for task in worker_tasks)
            with pytest.raises(RuntimeError, match="未就绪或已开始关闭"):
                await call_runner.call(lambda _app: asyncio.sleep(0), timeout_seconds=1.0)

            # 4. 停止时抛错（无主体异常）：原样带回停止异常、排空残留任务并退出线程。
            shutdown_boom = OSError("boom in lifespan shutdown")
            shutdown_bg_tasks: list[asyncio.Task] = []

            @asynccontextmanager
            async def failing_shutdown_lifespan(_app):
                bg_started = asyncio.Event()

                async def pending_bg():
                    bg_started.set()
                    await asyncio.Event().wait()

                shutdown_bg_tasks.append(
                    asyncio.create_task(pending_bg(), name="shutdown-residual-task")
                )
                await asyncio.wait_for(bg_started.wait(), 2.0)
                try:
                    yield
                finally:
                    raise shutdown_boom

            shutdown_runner = _ThreadedAppRunner(
                lambda: SimpleNamespace(
                    router=SimpleNamespace(lifespan_context=failing_shutdown_lifespan)
                ),
                startup_timeout=5.0,
                shutdown_timeout=5.0,
            )
            with pytest.raises(OSError) as shutdown_exc:
                async with shutdown_runner:
                    pass
            assert shutdown_exc.value is shutdown_boom
            assert shutdown_runner._ready.is_set()
            assert shutdown_runner._thread is not None and not shutdown_runner._thread.is_alive()
            assert shutdown_runner._loop is None
            assert len(shutdown_bg_tasks) == 1
            assert shutdown_bg_tasks[0].done() and shutdown_bg_tasks[0].cancelled()

            gc.collect()
            assert unraisable_events == []
            assert "Task was destroyed" not in caplog.text
            assert "InvalidStateError" not in caplog.text
            assert caplog.records == []
    finally:
        sys.unraisablehook = previous_unraisablehook


@pytest.mark.unit
async def test_clean_health_environment_guard_detects_residual_tasks_machine_ids_and_leases(
    monkeypatch,
):
    """启动前置守卫必须在进入新用例前立刻拦截残留任务、活线程、未释放机器号与残留 Redis 键。"""
    stored_keys: list[str] = []
    redis_init_kwargs: list[dict[str, object]] = []

    class FakeRedis:
        def __init__(self, **kwargs):
            redis_init_kwargs.append(kwargs)

        def __enter__(self):
            return self

        def __exit__(self, *_args):
            return False

        def scan_iter(self, match: str):
            prefix = match.rstrip("*")
            return iter([key for key in stored_keys if key.startswith(prefix)])

    class FakeDatabaseHandle(tuple):
        def __new__(cls):
            handle = super().__new__(cls, ({"redis_port": 6399}, "infra_unit", None))
            handle.lease = SimpleNamespace(
                repo_root=Path("."),
                assert_redis_exclusive=lambda _db: None,
            )
            return handle

    fake_db = FakeDatabaseHandle()
    monkeypatch.setattr(sys.modules[__name__], "verify_live_redis", lambda *_args, **_kwargs: None)

    _assert_clean_health_environment(fake_db, redis_factory=FakeRedis)
    assert redis_init_kwargs[-1]["socket_timeout"] == 5.0
    assert redis_init_kwargs[-1]["socket_connect_timeout"] == 5.0

    leaked_task = asyncio.create_task(asyncio.Event().wait(), name="websocket-instance")
    try:
        with pytest.raises(AssertionError, match="websocket-instance"):
            _assert_clean_health_environment(fake_db, redis_factory=FakeRedis)
    finally:
        leaked_task.cancel()
        await asyncio.gather(leaked_task, return_exceptions=True)

    thread_started = threading.Event()
    release_thread = threading.Event()

    def hold_standby_thread() -> None:
        thread_started.set()
        release_thread.wait(timeout=5.0)

    leaked_thread = threading.Thread(
        target=hold_standby_thread, name=STANDBY_THREAD_NAME, daemon=True
    )
    leaked_thread.start()
    try:
        assert thread_started.wait(timeout=2.0)
        with pytest.raises(AssertionError, match=STANDBY_THREAD_NAME):
            _assert_clean_health_environment(fake_db, redis_factory=FakeRedis)
    finally:
        release_thread.set()
        leaked_thread.join(timeout=2.0)
        assert not leaked_thread.is_alive()

    SnowflakeUtils.claim_machine_id(STANDBY_APP_SNOWFLAKE_MACHINE_ID)
    try:
        with pytest.raises(AssertionError, match=str(STANDBY_APP_SNOWFLAKE_MACHINE_ID)):
            _assert_clean_health_environment(fake_db, redis_factory=FakeRedis)
    finally:
        SnowflakeUtils.release_machine_id(STANDBY_APP_SNOWFLAKE_MACHINE_ID)

    stored_keys.append("websocket:health-leaked-websocket:instance:abc")
    try:
        with pytest.raises(AssertionError, match="websocket:health-leaked-websocket:instance:abc"):
            _assert_clean_health_environment(fake_db, redis_factory=FakeRedis)
    finally:
        stored_keys.clear()


@pytest.mark.parametrize("standby", [False, True])
async def test_health_app_rejects_unmarked_primary_before_startup_work(
    standby, monkeypatch, tmp_path_factory, mysql_pool_stub
):
    from unittest.mock import AsyncMock

    pool = mysql_pool_stub()
    pool.run = None
    resources = dict(mysql_port=3306, mysql_server_uuid="local", run_id="run_test")
    module = sys.modules[__name__]
    monkeypatch.setattr(module, "_assert_clean_health_environment", lambda db: None)
    monkeypatch.setattr(module, "_cleanup_health_redis_namespace", lambda db, namespace: None)
    monkeypatch.setattr(module, "_build_health_app_values", lambda db, folder, namespace: {})
    monkeypatch.setattr(
        ConnectionFactory, "create", staticmethod(lambda source, settings: pool.engine)
    )

    @asynccontextmanager
    async def lifespan(app):
        primary = ConnectionFactory.create(SimpleNamespace(role="primary"), None)
        async with primary.begin() as connection:
            await connection.exec_driver_sql("CREATE TABLE task(id int)")
        yield

    app = SimpleNamespace(
        router=SimpleNamespace(lifespan_context=lifespan),
        state=SimpleNamespace(bootstrap=SimpleNamespace(base_dir=tmp_path_factory.getbasetemp())),
    )
    monkeypatch.setattr(StarterServer, "create_app", lambda **kw: app)
    monkeypatch.setattr(module, "_wait_background_tasks_idle", AsyncMock())
    monkeypatch.setattr(
        module, "wait_ready", AsyncMock(side_effect=AssertionError("未核验便进入就绪探测"))
    )
    database = resources, "owned", None
    try:
        async with asyncio.timeout(10):
            with pytest.raises(ResourceOwnershipError, match="无法核实数据库实例或运行标记"):
                if standby:
                    await test_job_standby_and_owner_are_both_healthy(app, database)
                else:
                    async with aclosing(
                        health_app.__wrapped__(database, tmp_path_factory)
                    ) as fixture:
                        await anext(fixture)
        assert pool.operations == ["instance", "run"]
    finally:
        await asyncio.wait_for(pool.engine.dispose(), timeout=5)
