import asyncio
import inspect
import json
import os
import subprocess
from collections.abc import Awaitable, Callable, Mapping, Sequence
from pathlib import Path
from typing import Any
from uuid import uuid4

import pytest
from httpx import ASGITransport, AsyncClient

from fixtures.resource_ownership import (
    ResourceOwnershipError,
    ensure_within_controlled_temp,
    load_system_resources,
)
from framework.starter_cache.public import CacheHandler
from framework.starter_security.public import SecurityRealm, SecurityService
from framework.starter_web.public import RoutePolicy
from module_system.dal.cache.system_cache_key_constants import SystemCacheKeyConstants

pytestmark = pytest.mark.asyncio(loop_scope="module")
PREFIX = "/admin-api/infra/cache/monitor"
REPO_ROOT = Path(__file__).resolve().parents[2]
_FAULT_CONTAINER_PREFIX = "dushan-unattended-"
_DEFAULT_WSL_DISTRO = "Ubuntu-24.04"
_INSPECT_FORMAT = (
    "{{.Id}}|{{.Name}}|{{.State.Status}}|"
    '{{index .Config.Labels "dushan.managed"}}|'
    '{{index .Config.Labels "dushan.resource_root"}}|'
    '{{index .Config.Labels "dushan.run_id"}}'
)


def _resolve_wsl_distro() -> str:
    if "DUSHAN_WSL_DISTRO" not in os.environ:
        return _DEFAULT_WSL_DISTRO
    distro = os.environ["DUSHAN_WSL_DISTRO"].strip()
    if not distro:
        raise ValueError("环境变量 DUSHAN_WSL_DISTRO 显式设置时不能为空")
    return distro


def _linux_path(path: Path | str) -> str:
    resolved = Path(path).resolve().as_posix()
    if len(resolved) >= 2 and resolved[1] == ":":
        return "/mnt/" + resolved[0].lower() + resolved[2:]
    return resolved


def _build_docker_command(
    action_args: Sequence[str],
    *,
    cwd: Path,
    temp_dir: Path,
    config_dir: Path,
    wsl_distro: str,
) -> list[str]:
    return [
        "wsl.exe",
        "-d",
        wsl_distro,
        "-u",
        "root",
        "--cd",
        _linux_path(cwd),
        "--exec",
        "env",
        f"TMPDIR={_linux_path(temp_dir)}",
        f"TEMP={_linux_path(temp_dir)}",
        f"TMP={_linux_path(temp_dir)}",
        "docker",
        "--config",
        _linux_path(config_dir),
        *action_args,
    ]


def _inspect_redis_container(
    reference: str,
    *,
    cwd: Path,
    temp_dir: Path,
    config_dir: Path,
    wsl_distro: str,
    timeout: float = 15.0,
) -> dict[str, str]:
    command = _build_docker_command(
        ("inspect", "--type", "container", "--format", _INSPECT_FORMAT, reference),
        cwd=cwd,
        temp_dir=temp_dir,
        config_dir=config_dir,
        wsl_distro=wsl_distro,
    )
    result = subprocess.run(
        command,
        check=False,
        capture_output=True,
        text=True,
        timeout=timeout,
    )
    if result.returncode != 0:
        detail = result.stderr.strip() or result.stdout.strip()
        raise ResourceOwnershipError(
            f"查询故障注入目标 Redis 容器 {reference!r} 失败（退出码 {result.returncode}）：{detail}"
        )
    parts = result.stdout.strip().split("|")
    if len(parts) != 6:
        raise ResourceOwnershipError(
            f"故障注入目标 Redis 容器 {reference!r} 元数据格式非法：{result.stdout.strip()!r}"
        )
    return {
        "id": parts[0].strip(),
        "name": parts[1].strip().lstrip("/"),
        "status": parts[2].strip(),
        "managed": parts[3].strip(),
        "resource_root": parts[4].strip(),
        "run_id": parts[5].strip(),
    }


def validate_redis_fault_target(
    *,
    container_env: str,
    resource_value: str | None,
    repo_root: Path,
    inspect_fn: Callable[[str], Mapping[str, str]],
) -> dict[str, str]:
    """在任何测试库创建或应用装配前，验证故障注入目标确为本轮专属隔离 Redis 容器。"""
    if not isinstance(container_env, str) or not container_env.strip():
        raise ValueError("环境变量 DUSHAN_REDIS_FAULT_CONTAINER 显式设置时不能为空")
    container = container_env.strip()
    if not container.startswith(_FAULT_CONTAINER_PREFIX):
        raise ResourceOwnershipError(
            f"拒绝故障注入：目标容器名 {container!r} 缺少受控隔离前缀 {_FAULT_CONTAINER_PREFIX!r}"
        )
    if resource_value is None or not resource_value.strip():
        raise ResourceOwnershipError(
            "故障注入必须提供本轮专属隔离容器清单 DUSHAN_SYSTEM_RESOURCES，拒绝执行"
        )
    resources = load_system_resources(resource_value, repo_root=repo_root)
    runtime_type = resources["redis_runtime_type"] if "redis_runtime_type" in resources else None
    if runtime_type == "process":
        raise ResourceOwnershipError(
            "当前资源清单指向本地进程 Redis（redis_runtime_type=process），"
            "不支持容器故障注入；请勿对固定本地共享资源执行暂停，改用专属隔离 Redis 容器清单"
        )
    if runtime_type != "docker_container":
        raise ResourceOwnershipError(
            "当前资源清单未声明专属隔离容器类型（需要 redis_runtime_type='docker_container'），"
            f"实际为 {runtime_type!r}，拒绝故障注入"
        )
    manifest_container = resources["redis_container"] if "redis_container" in resources else None
    manifest_container_id = (
        resources["redis_container_id"] if "redis_container_id" in resources else None
    )
    if not isinstance(manifest_container, str) or not manifest_container.strip():
        raise ResourceOwnershipError("资源清单缺少非空字段 redis_container，拒绝故障注入")
    if not isinstance(manifest_container_id, str) or not manifest_container_id.strip():
        raise ResourceOwnershipError("资源清单缺少非空字段 redis_container_id，拒绝故障注入")
    manifest_container = manifest_container.strip()
    manifest_container_id = manifest_container_id.strip()
    if container != manifest_container:
        raise ResourceOwnershipError(
            f"故障注入目标容器 {container!r} 与资源清单声明的 redis_container "
            f"{manifest_container!r} 不一致，拒绝操作"
        )

    inspected = inspect_fn(manifest_container_id)
    if inspected["id"] != manifest_container_id:
        raise ResourceOwnershipError(
            f"实时容器 ID（{inspected['id']!r}）与清单 redis_container_id "
            f"（{manifest_container_id!r}）不符，拒绝故障注入"
        )
    if inspected["name"] != manifest_container:
        raise ResourceOwnershipError(
            f"实时容器名称（{inspected['name']!r}）与清单 redis_container "
            f"（{manifest_container!r}）不符，拒绝故障注入"
        )
    if inspected["managed"] != "true":
        raise ResourceOwnershipError(
            f"容器 {manifest_container_id} 缺少 dushan.managed=true 标签，拒绝故障注入"
        )
    if inspected["run_id"] != resources["run_id"]:
        raise ResourceOwnershipError(
            f"容器 {manifest_container_id} 归属 run_id（{inspected['run_id']!r}）"
            f"与当前清单（{resources['run_id']!r}）不符，拒绝故障注入"
        )
    if not inspected["resource_root"]:
        raise ResourceOwnershipError(
            f"容器 {manifest_container_id} 缺少 dushan.resource_root 标签，拒绝故障注入"
        )
    inspected_root = os.path.normcase(os.path.realpath(inspected["resource_root"]))
    expected_root = os.path.normcase(os.path.realpath(resources["resource_root"]))
    if inspected_root != expected_root:
        raise ResourceOwnershipError(
            f"容器 {manifest_container_id} 归属目录（{inspected_root}）"
            f"与当前清单（{expected_root}）不符，拒绝故障注入"
        )
    if inspected["status"] != "running":
        raise ResourceOwnershipError(
            f"故障注入前容器 {manifest_container_id} 未处于 running 状态"
            f"（实际：{inspected['status']!r}），拒绝执行"
        )
    return {
        "container": manifest_container,
        "container_id": manifest_container_id,
        "run_id": resources["run_id"],
        "resource_root": resources["resource_root"],
    }


async def run_redis_container_outage(
    container_id: str,
    *,
    pause_fn: Callable[[str], Awaitable[None]],
    unpause_fn: Callable[[str], Awaitable[None]],
    inspect_status_fn: Callable[[str], Awaitable[str]],
    wait_outage_fn: Callable[[], Awaitable[None]],
    recovery_timeout: float = 20.0,
) -> None:
    """将暂停尝试纳入恢复保护范围；超时、取消或状态未知时按同一容器 ID 核实状态并恢复。"""
    pause_attempted = False
    primary_error: BaseException | None = None
    try:
        pause_attempted = True
        await pause_fn(container_id)
        await wait_outage_fn()
    except BaseException as exc:
        primary_error = exc
        raise
    finally:
        if pause_attempted:
            recovery_error: BaseException | None = None
            try:
                async with asyncio.timeout(recovery_timeout):
                    current_status: str | None = None
                    try:
                        current_status = await inspect_status_fn(container_id)
                    except Exception:
                        current_status = None
                    if current_status != "running":
                        await unpause_fn(container_id)
                        recovered_status = await inspect_status_fn(container_id)
                        if recovered_status != "running":
                            raise RuntimeError(
                                f"容器 {container_id} 执行恢复后仍未回到 running 状态"
                                f"（实际：{recovered_status!r}）"
                            )
            except BaseException as exc:
                recovery_error = exc
            if recovery_error is not None:
                if primary_error is not None:
                    primary_error.add_note(f"Redis 容器故障恢复失败：{recovery_error!r}")
                else:
                    raise recovery_error


@pytest.fixture(scope="module")
def redis_fault_target(tmp_path_factory) -> dict[str, Any]:
    if "DUSHAN_REDIS_FAULT_CONTAINER" not in os.environ:
        pytest.skip("requires an explicitly selected isolated Redis container")
    wsl_distro = _resolve_wsl_distro()
    work_dir = tmp_path_factory.mktemp("redis-fault-cli")
    ensure_within_controlled_temp(work_dir, repo_root=REPO_ROOT, label="故障注入临时目录")
    config_dir = work_dir / "docker-cli"
    config_dir.mkdir(exist_ok=True)
    resource_value = (
        os.environ["DUSHAN_SYSTEM_RESOURCES"] if "DUSHAN_SYSTEM_RESOURCES" in os.environ else None
    )
    target = validate_redis_fault_target(
        container_env=os.environ["DUSHAN_REDIS_FAULT_CONTAINER"],
        resource_value=resource_value,
        repo_root=REPO_ROOT,
        inspect_fn=lambda ref: _inspect_redis_container(
            ref,
            cwd=Path.cwd(),
            temp_dir=work_dir,
            config_dir=config_dir,
            wsl_distro=wsl_distro,
        ),
    )
    return {
        **target,
        "wsl_distro": wsl_distro,
        "temp_dir": work_dir,
        "config_dir": config_dir,
    }


async def seeded_cache(infra_app, admin_client):
    application = infra_app.state.application_context
    with application.execution(), infra_app.state.database.scope():
        async with application.container.get(SecurityService).authorized(
            admin_client.headers["Authorization"].removeprefix("Bearer "),
            RoutePolicy(realm=SecurityRealm.ACCOUNT),
        ):
            cache = application.container.get(CacheHandler)
            client = cache.get_client(SystemCacheKeyConstants.ROLE)
            key = cache.build_full_key(SystemCacheKeyConstants.ROLE, "cleanup-test")
            ticket = cache.build_full_key(SystemCacheKeyConstants.QR_LOGIN, "cleanup-test")
            foreign = "unregistered:role:cleanup-test"
            await client.mset({key: "{}", ticket: "{}", foreign: "{}", "custom:keep": "keep"})
            return client, key, ticket, foreign


async def cleanup(admin_client, preset, **extra):
    return (
        await admin_client.post(
            PREFIX + "/cleanup-preset", json={"dbName": "default", "preset": preset, **extra}
        )
    ).json()


async def test_owner_sees_categorized_presets_and_business_cleanup_is_bounded(
    infra_app, admin_client
):
    response = (
        await admin_client.get(PREFIX + "/cleanup-presets", params={"dbName": "default"})
    ).json()
    assert response["code"] == 0, response
    presets = {item["code"]: item for item in response["data"]}
    assert set(presets) == {"business", "authentication", "mq", "jobs"}
    assert presets["business"]["highRisk"] is False
    assert all(presets[code]["highRisk"] for code in ("authentication", "mq", "jobs"))
    client, key, ticket, foreign = await seeded_cache(infra_app, admin_client)
    lease_key = infra_app.state.job.lease.key
    lease_token = await client.get(lease_key)
    response = await cleanup(admin_client, "business")
    assert response["code"] == 0 and response["data"] >= 1, response
    assert await client.get(key) is None
    assert await client.get(ticket) == "{}"
    assert await client.get(foreign) == "{}"
    assert await client.get("custom:keep") == "keep"
    assert await client.get(lease_key) == lease_token
    assert (await admin_client.get("/admin-api/system/auth/get-permission-info")).json()[
        "code"
    ] == 0


@pytest.mark.skipif(
    "DUSHAN_REDIS_FAULT_CONTAINER" not in os.environ,
    reason="requires an explicitly selected isolated Redis container",
)
async def test_redis_server_outage_recovers_mq_and_job(
    redis_fault_target, infra_app, infra_database, admin_client
):
    resources = infra_database[0]
    container_id = redis_fault_target["container_id"]
    assert redis_fault_target["container"] == resources["redis_container"]
    assert container_id == resources["redis_container_id"]
    assert redis_fault_target["run_id"] == resources["run_id"]

    cwd = Path.cwd()
    temp_dir = redis_fault_target["temp_dir"]
    config_dir = redis_fault_target["config_dir"]
    wsl_distro = redis_fault_target["wsl_distro"]

    async def docker_action(action: str, target_id: str) -> None:
        command = _build_docker_command(
            (action, target_id),
            cwd=cwd,
            temp_dir=temp_dir,
            config_dir=config_dir,
            wsl_distro=wsl_distro,
        )
        await asyncio.to_thread(
            subprocess.run, command, check=True, capture_output=True, text=True, timeout=15
        )

    async def inspect_status(target_id: str) -> str:
        inspected = await asyncio.to_thread(
            _inspect_redis_container,
            target_id,
            cwd=cwd,
            temp_dir=temp_dir,
            config_dir=config_dir,
            wsl_distro=wsl_distro,
            timeout=15.0,
        )
        return inspected["status"]

    async def wait_outage() -> None:
        async with asyncio.timeout(25):
            while (
                infra_app.state.job.owner
                or not infra_app.state.mq.resources()["recovering_consumers"]
            ):
                await asyncio.sleep(0.05)

    previous = infra_app.state.job.lease
    actors = dict(infra_app.state.mq.actors)
    await run_redis_container_outage(
        container_id,
        pause_fn=lambda cid: docker_action("pause", cid),
        unpause_fn=lambda cid: docker_action("unpause", cid),
        inspect_status_fn=inspect_status,
        wait_outage_fn=wait_outage,
    )
    async with asyncio.timeout(25):
        while (
            infra_app.state.job.lease is previous
            or infra_app.state.job.phase != "running"
            or infra_app.state.mq.resources()["recovering_consumers"]
        ):
            await asyncio.sleep(0.05)
    assert not infra_app.state.mq.paused
    assert infra_app.state.mq.actors == actors and all(
        not actor.done() for actor in actors.values()
    )
    assert (await admin_client.get("/admin-api/system/auth/get-permission-info")).json()[
        "code"
    ] == 0


async def test_authentication_cleanup_requires_confirmation_and_preserves_business_cache(
    infra_app, admin_client
):
    client, key, ticket, foreign = await seeded_cache(infra_app, admin_client)
    assert (await cleanup(admin_client, "authentication"))["code"] != 0
    assert await client.get(ticket) == "{}"
    response = await cleanup(admin_client, "authentication", confirmation="CLEAR")
    assert response["code"] == 0, response
    assert await client.get(ticket) is None
    assert await client.get(key) == "{}" and await client.get(foreign) == "{}"
    assert (await admin_client.get("/admin-api/system/auth/get-permission-info")).json()[
        "code"
    ] == 0


async def test_mq_cleanup_is_limited_to_this_application(infra_app, admin_client):
    client, key, ticket, _ = await seeded_cache(infra_app, admin_client)
    response = (
        await admin_client.get(PREFIX + "/cleanup-presets", params={"dbName": "default"})
    ).json()
    preset = next(item for item in response["data"] if item["code"] == "mq")
    owned = preset["patterns"][0].removesuffix("*") + "cleanup-test"
    foreign = "mq:another-application:cleanup-test"
    await client.mset({owned: "test", foreign: "keep"})
    assert (await cleanup(admin_client, "mq"))["code"] != 0
    assert await client.get(owned) == "test"
    response = await cleanup(admin_client, "mq", confirmation="CLEAR")
    assert response["code"] == 0, response
    assert await client.get(owned) is None and await client.get(foreign) == "keep"
    assert await client.get(key) == "{}" and await client.get(ticket) == "{}"


async def test_job_cleanup_reelects_owner_without_deleting_definitions(
    infra_app, infra_database, admin_client
):
    with infra_database[2].cursor() as cursor:
        cursor.execute("SELECT COUNT(*) FROM infra_job WHERE deleted=0")
        before = cursor.fetchone()[0]
    previous = infra_app.state.job.lease
    response = await cleanup(admin_client, "jobs", confirmation="CLEAR")
    assert response["code"] == 0, response
    async with asyncio.timeout(25):
        while infra_app.state.job.lease is previous or infra_app.state.job.phase != "running":
            await asyncio.sleep(0.05)
    with infra_database[2].cursor() as cursor:
        cursor.execute("SELECT COUNT(*) FROM infra_job WHERE deleted=0")
        assert cursor.fetchone()[0] == before


async def test_nonowner_cannot_manage_redis_even_with_legacy_super_role(
    infra_app, infra_database, admin_client
):
    username = "cache" + uuid4().hex[:8]
    created = (
        await admin_client.post(
            "/admin-api/system/user/create",
            json={"username": username, "nickname": "NotOwner", "password": "CacheTest123!"},
        )
    ).json()
    assert created["code"] == 0, created
    with infra_database[2].cursor() as cursor:
        cursor.execute(
            "INSERT INTO system_user_role (id,user_id,role_id,creator,updater,create_time,update_time,deleted) VALUES (900000000000000119,%s,10100000040001,'test','test',NOW(),NOW(),0)",
            (created["data"],),
        )
    async with AsyncClient(
        transport=ASGITransport(app=infra_app), base_url="http://testserver"
    ) as client:
        login = (
            await client.post(
                "/admin-api/system/auth/login",
                json={"username": username, "password": "CacheTest123!"},
            )
        ).json()
        assert login["code"] == 0, login
        client.headers["Authorization"] = "Bearer " + login["data"]["accessToken"]
        for path, params in (("/cleanup-presets", {"dbName": "default"}), ("/db-list", {})):
            assert (await client.get(PREFIX + path, params=params)).json()["code"] != 0
        for preset in ("business", "authentication", "mq", "jobs"):
            assert (await cleanup(client, preset, confirmation="CLEAR"))["code"] != 0
        assert (
            await client.delete(
                PREFIX + "/clear-cache-all",
                params={"dbName": "default", "confirmation": "CLEAR"},
            )
        ).json()["code"] != 0
    assert (await cleanup(admin_client, "business", dbName="not-configured"))["code"] != 0


async def test_owner_retains_full_clear_and_runtime_recovers(
    infra_app, infra_database, admin_client
):
    infra_database.lease.assert_redis_exclusive(0)
    client, _, _, foreign = await seeded_cache(infra_app, admin_client)
    previous = infra_app.state.job.lease
    response = (
        await admin_client.delete(
            PREFIX + "/clear-cache-all",
            params={"dbName": "default", "confirmation": "CLEAR"},
        )
    ).json()
    assert response["code"] == 0, response
    assert await client.get(foreign) is None and await client.get("custom:keep") is None
    async with asyncio.timeout(25):
        while (
            infra_app.state.job.lease is previous
            or infra_app.state.job.phase != "running"
            or infra_app.state.mq.resources()["recovering_consumers"]
        ):
            await asyncio.sleep(0.05)
    assert (await admin_client.get("/admin-api/system/auth/get-permission-info")).json()[
        "code"
    ] == 0


async def test_exclusive_redis_guard_blocks_full_clear_on_lost_lock_or_wrong_db(tmp_path):
    """未持锁、锁已失或库号未获许可时，全量缓存清理前复验必须失败且零写入。"""
    from fixtures.resource_ownership import (
        ExclusiveResourceLock,
        ResourceLease,
        ResourceOwnershipError,
    )

    temp_root = tmp_path / "Temp"
    res_root = temp_root / "isolated"
    redis_dir = res_root / "redis"
    lock_dir = res_root / "locks"
    redis_dir.mkdir(parents=True)
    lock_dir.mkdir(parents=True)

    resources = {
        "schema_version": 2,
        "run_id": "run_clear_guard_01",
        "resource_root": str(res_root),
        "lock_dir": str(lock_dir),
        "mysql_bin": str(tmp_path),
        "mysql_datadir": str(res_root / "mysql/data"),
        "mysql_pid_file": str(res_root / "mysql/mysqld.pid"),
        "mysql_port": 39991,
        "mysql_pid": 1001,
        "mysql_server_uuid": "uuid-clear-guard",
        "redis_dir": str(redis_dir),
        "redis_dir_resolved": str(redis_dir),
        "redis_port": 39992,
        "redis_pid": 31002,
        "redis_server_pid": 1002,
        "redis_run_id": "redis-run-clear-guard",
        "allowed_redis_dbs": [0],
    }

    class FakeRedis:
        def __init__(self, *, run_id: str):
            self._run_id = run_id
            self.flushed = 0

        def config_get(self, key: str):
            return {"dir": str(redis_dir)}

        def info(self, section: str):
            return {"run_id": self._run_id, "process_id": 1002, "tcp_port": 39992}

        def flushdb(self):
            self.flushed += 1

        def close(self):
            pass

    (res_root / "resources.json").write_text(json.dumps(resources), encoding="utf-8")
    lock = ExclusiveResourceLock(
        lock_dir / "redis-db-0.lock",
        resource_root=res_root,
        run_id=resources["run_id"],
        purpose="cache_cleanup_guard",
    ).acquire()
    try:
        lease = ResourceLease(
            resources=resources,
            repo_root=tmp_path,
            redis_lock=lock,
            redis_db=0,
            redis_factory=lambda **kwargs: FakeRedis(run_id="redis-run-clear-guard"),
        )
        lease.assert_redis_exclusive(0)
        with pytest.raises(ResourceOwnershipError, match="未持有 Redis 逻辑库 13"):
            lease.assert_redis_exclusive(13)

        reused_port_lease = ResourceLease(
            resources=resources,
            repo_root=tmp_path,
            redis_lock=lock,
            redis_db=0,
            redis_factory=lambda **kwargs: FakeRedis(run_id="another-redis-instance"),
        )
        with pytest.raises(ResourceOwnershipError, match="端口复用"):
            reused_port_lease.assert_redis_exclusive(0)

        lock.release()
        with pytest.raises(ResourceOwnershipError, match="独占锁"):
            lease.assert_redis_exclusive(0)
    finally:
        lock.release()


def _write_fault_manifest(tmp_path: Path, **extra: Any) -> tuple[Path, dict[str, Any]]:
    res_root = tmp_path / "Temp/fault-isolated"
    mysql_data = res_root / "mysql/data"
    redis_dir = res_root / "redis"
    lock_dir = res_root / "locks"
    for directory in (mysql_data, redis_dir, lock_dir):
        directory.mkdir(parents=True, exist_ok=True)
    payload: dict[str, Any] = {
        "schema_version": 2,
        "run_id": "run_fault_guard_01",
        "resource_root": str(res_root),
        "lock_dir": str(lock_dir),
        "mysql_bin": str(tmp_path),
        "mysql_datadir": str(mysql_data),
        "mysql_pid_file": str(res_root / "mysql/mysqld.pid"),
        "mysql_port": 39801,
        "mysql_pid": 1001,
        "mysql_server_uuid": "uuid-fault-guard",
        "redis_dir": str(redis_dir),
        "redis_dir_resolved": str(redis_dir),
        "redis_port": 39802,
        "redis_pid": 31002,
        "redis_server_pid": 1002,
        "redis_run_id": "redis-run-fault-guard",
        "allowed_redis_dbs": [0],
    }
    payload.update(extra)
    manifest = res_root / "resources.json"
    manifest.write_text(json.dumps(payload), encoding="utf-8")
    return manifest, payload


async def test_redis_fault_target_rejects_local_process_manifest_before_setup(tmp_path):
    """本地进程清单（含显式 process 或缺容器类型）必须在任何数据库与应用装配前即被拒绝。"""
    params = list(inspect.signature(test_redis_server_outage_recovers_mq_and_job).parameters)
    assert params[0] == "redis_fault_target"
    assert params.index("redis_fault_target") < params.index("infra_database")
    assert params.index("redis_fault_target") < params.index("infra_app")

    inspect_calls: list[str] = []

    def fail_if_inspected(ref: str) -> dict[str, str]:
        inspect_calls.append(ref)
        raise AssertionError("本地进程清单不应触发 docker inspect")

    process_manifest, _ = _write_fault_manifest(tmp_path, redis_runtime_type="process")
    with pytest.raises(ResourceOwnershipError, match="本地进程 Redis"):
        validate_redis_fault_target(
            container_env="dushan-unattended-redis-1",
            resource_value=str(process_manifest),
            repo_root=tmp_path,
            inspect_fn=fail_if_inspected,
        )
    assert inspect_calls == []

    untyped_manifest, _ = _write_fault_manifest(tmp_path)
    with pytest.raises(ResourceOwnershipError, match="redis_runtime_type"):
        validate_redis_fault_target(
            container_env="dushan-unattended-redis-1",
            resource_value=str(untyped_manifest),
            repo_root=tmp_path,
            inspect_fn=fail_if_inspected,
        )
    assert inspect_calls == []

    with pytest.raises(ValueError, match="不能为空"):
        validate_redis_fault_target(
            container_env="   ",
            resource_value=str(process_manifest),
            repo_root=tmp_path,
            inspect_fn=fail_if_inspected,
        )
    with pytest.raises(ResourceOwnershipError, match="受控隔离前缀"):
        validate_redis_fault_target(
            container_env="shared-prod-redis",
            resource_value=str(process_manifest),
            repo_root=tmp_path,
            inspect_fn=fail_if_inspected,
        )


async def test_redis_fault_target_verifies_container_ownership_and_running_state(tmp_path):
    """专属隔离容器必须通过容器名、ID、托管标签、run_id、目录与 running 状态实时核验。"""
    cid = "a" * 64
    manifest, payload = _write_fault_manifest(
        tmp_path,
        redis_runtime_type="docker_container",
        redis_container="dushan-unattended-redis-isolated",
        redis_container_id=cid,
    )
    valid_meta = {
        "id": cid,
        "name": "dushan-unattended-redis-isolated",
        "status": "running",
        "managed": "true",
        "resource_root": payload["resource_root"],
        "run_id": payload["run_id"],
    }
    inspected_refs: list[str] = []

    def inspect_ok(ref: str) -> dict[str, str]:
        inspected_refs.append(ref)
        return dict(valid_meta)

    target = validate_redis_fault_target(
        container_env="dushan-unattended-redis-isolated",
        resource_value=str(manifest),
        repo_root=tmp_path,
        inspect_fn=inspect_ok,
    )
    assert inspected_refs == [cid]
    assert target["container_id"] == cid

    with pytest.raises(ResourceOwnershipError, match="不一致"):
        validate_redis_fault_target(
            container_env="dushan-unattended-other",
            resource_value=str(manifest),
            repo_root=tmp_path,
            inspect_fn=inspect_ok,
        )

    for field, bad_value, pattern in (
        ("id", "b" * 64, "实时容器 ID"),
        ("name", "dushan-unattended-wrong", "实时容器名称"),
        ("managed", "false", "dushan.managed=true"),
        ("run_id", "other_run_id", "归属 run_id"),
        ("resource_root", "", "缺少 dushan.resource_root"),
        ("resource_root", str(tmp_path / "Temp/other-root"), "归属目录"),
        ("status", "paused", "running 状态"),
    ):
        tampered = dict(valid_meta)
        tampered[field] = bad_value
        with pytest.raises(ResourceOwnershipError, match=pattern):
            validate_redis_fault_target(
                container_env="dushan-unattended-redis-isolated",
                resource_value=str(manifest),
                repo_root=tmp_path,
                inspect_fn=lambda _ref, meta=tampered: meta,
            )


async def test_redis_container_outage_recovers_on_pause_timeout_cancel_and_status_check():
    """暂停超时、任务取消或状态未知时均按容器 ID 恢复；未实际暂停时跳过冗余恢复。"""
    cid = "c" * 64

    # 1. pause 命令超时但容器已进入 paused 状态：恢复必须执行 unpause 并保留原 TimeoutExpired。
    state = {"status": "running"}
    unpaused: list[str] = []

    async def pause_then_timeout(target_id: str) -> None:
        state["status"] = "paused"
        raise subprocess.TimeoutExpired(cmd=["docker", "pause", target_id], timeout=15)

    async def unpause_ok(target_id: str) -> None:
        unpaused.append(target_id)
        state["status"] = "running"

    async def inspect_state(target_id: str) -> str:
        assert target_id == cid
        return state["status"]

    async def never_reached() -> None:
        raise AssertionError("wait_outage_fn 不应在 pause 失败后执行")

    with pytest.raises(subprocess.TimeoutExpired):
        await run_redis_container_outage(
            cid,
            pause_fn=pause_then_timeout,
            unpause_fn=unpause_ok,
            inspect_status_fn=inspect_state,
            wait_outage_fn=never_reached,
        )
    assert unpaused == [cid]
    assert state["status"] == "running"

    # 2. pause 期间被外部取消且容器已暂停：finally 仍完成 unpause 并重抛 CancelledError。
    state["status"] = "running"
    unpaused.clear()

    async def pause_then_cancel(target_id: str) -> None:
        state["status"] = "paused"
        raise asyncio.CancelledError()

    with pytest.raises(asyncio.CancelledError):
        await run_redis_container_outage(
            cid,
            pause_fn=pause_then_cancel,
            unpause_fn=unpause_ok,
            inspect_status_fn=inspect_state,
            wait_outage_fn=never_reached,
        )
    assert unpaused == [cid]
    assert state["status"] == "running"

    # 3. pause 在生效前即失败（容器保持 running）：不执行多余 unpause，保留原异常。
    state["status"] = "running"
    unpaused.clear()

    async def pause_fails_before_effect(target_id: str) -> None:
        raise subprocess.CalledProcessError(1, ["docker", "pause", target_id])

    with pytest.raises(subprocess.CalledProcessError):
        await run_redis_container_outage(
            cid,
            pause_fn=pause_fails_before_effect,
            unpause_fn=unpause_ok,
            inspect_status_fn=inspect_state,
            wait_outage_fn=never_reached,
        )
    assert unpaused == []

    # 4. 恢复前初次 inspect 失败（状态未知）：仍须执行 unpause 并复核回到 running。
    state["status"] = "running"
    unpaused.clear()
    inspect_attempts = {"count": 0}

    async def inspect_flaky_once(target_id: str) -> str:
        inspect_attempts["count"] += 1
        if inspect_attempts["count"] == 1:
            raise ResourceOwnershipError("瞬时 inspect 失败")
        return state["status"]

    with pytest.raises(subprocess.TimeoutExpired):
        await run_redis_container_outage(
            cid,
            pause_fn=pause_then_timeout,
            unpause_fn=unpause_ok,
            inspect_status_fn=inspect_flaky_once,
            wait_outage_fn=never_reached,
        )
    assert unpaused == [cid]
    assert inspect_attempts["count"] == 2
    assert state["status"] == "running"
