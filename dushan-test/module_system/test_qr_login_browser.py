import asyncio
import json
import os
import socket
import sys
from pathlib import Path
from uuid import uuid4

import httpx
import pytest
import uvicorn
from starlette.applications import Starlette

from fixtures.resource_ownership import (
    TEST_BINDING_PATH,
    ensure_within_controlled_temp,
    install_test_binding_middleware,
)

EXPECTED_QR_CHECKS = [
    "PC login displays a real same-origin QR code",
    "Foreign origin is rejected",
    "Unauthenticated phone signs in and returns to confirmation",
    "Phone approval creates the PC session and loads permissions",
    "A consumed ticket cannot be replayed",
    "PC profile hides the scanner",
    "Phone login persists across page reloads",
    "Phone profile scanner decodes camera frames and releases the camera",
    "A rejected ticket cannot be consumed",
    "Cancellation does not log in the PC",
    "An expired ticket cannot be consumed",
]


def resolve_qr_base_path(raw: str | None) -> str:
    """规范化扫码验收站点子路径（默认 /），非法路径直接报错。"""
    if raw is None:
        return "/"
    value = raw.strip()
    if not value or not value.startswith("/") or any(ch in value for ch in ("?", "#", "\\")):
        raise ValueError(f"DUSHAN_QR_BASE_PATH 非法：{raw!r}")
    if ".." in value.split("/"):
        raise ValueError(f"DUSHAN_QR_BASE_PATH 不能包含 ..：{raw!r}")
    return value if value.endswith("/") else f"{value}/"


def resolve_qr_python_executable(raw: str | None) -> str:
    """解析供扫码浏览器脚本生成摄像头流使用的 Python 解释器路径。"""
    candidate = sys.executable if raw is None else raw.strip()
    if not candidate:
        raise ValueError("DUSHAN_QR_PYTHON 显式设置时不能为空")
    resolved = Path(candidate).resolve()
    if not resolved.is_file():
        raise FileNotFoundError(f"指定的扫码 Python 解释器不存在：{resolved}")
    return str(resolved)


def validate_qr_browser_workdir(
    workdir_raw: str | None, *, repo_root: Path | None = None
) -> tuple[Path, Path]:
    """在启动服务前校验扫码验收工作目录位于受控临时目录且无残留描述/结果文件。"""
    if workdir_raw is not None and not workdir_raw.strip():
        raise ValueError("DUSHAN_QR_WORKDIR 显式设置时不能为空")
    base_repo = Path(__file__).resolve().parents[2] if repo_root is None else repo_root
    target = (
        base_repo / "Temp/qr-login-production/browser"
        if workdir_raw is None
        else Path(workdir_raw.strip())
    )
    work = ensure_within_controlled_temp(target, repo_root=repo_root, label="DUSHAN_QR_WORKDIR")
    result_path = work / "result.json"
    server_json_path = work / "server.json"
    if result_path.exists():
        raise FileExistsError(f"目录中残留历史 result.json，拒绝直接采信：{result_path}")
    if server_json_path.exists():
        raise FileExistsError(f"目录中残留历史 server.json，拒绝复用旧目录：{server_json_path}")
    return work, result_path


def prepare_qr_browser_session(
    workdir_raw: str | None,
    *,
    api_port: int,
    web_port: int,
    binding: dict,
    admin_password: str,
    base_path: str,
    python_executable: str,
    repo_root: Path | None = None,
) -> tuple[Path, Path, str]:
    """在服务就绪后原子写出本轮扫码验收自描述 server.json。"""
    work, result_path = validate_qr_browser_workdir(workdir_raw, repo_root=repo_root)
    history_mode = os.environ.get("DUSHAN_QR_HISTORY", "history")
    if history_mode not in {"hash", "history"}:
        raise ValueError("DUSHAN_QR_HISTORY 无效")
    run_id = uuid4().hex
    work.mkdir(parents=True, exist_ok=True)
    server_json_path = work / "server.json"
    temp_path = work / f".server.{os.getpid()}.tmp"
    temp_path.write_text(
        json.dumps(
            {
                "runId": run_id,
                "binding": binding,
                "historyMode": history_mode,
                "apiPort": api_port,
                "webPort": web_port,
                "basePath": base_path,
                "pythonExecutable": python_executable,
                "adminPassword": admin_password,
            }
        ),
        encoding="utf-8",
    )
    temp_path.chmod(0o600)
    os.replace(temp_path, server_json_path)
    return work, result_path, run_id


async def wait_for_qr_server_ready(
    api_port: int,
    *,
    server,
    task: asyncio.Task,
    timeout_seconds: float = 20.0,
) -> dict:
    """等待 uvicorn 监听就绪且本地绑定探针返回 HTTP 200 JSON（lockHeld=True），消除就绪竞态。"""
    url = f"http://127.0.0.1:{api_port}{TEST_BINDING_PATH}"
    async with asyncio.timeout(timeout_seconds):
        while not server.started:
            if task.done():
                await task
                raise RuntimeError("扫码浏览器宿主 uvicorn 在就绪前已退出")
            await asyncio.sleep(0.05)
        async with httpx.AsyncClient(timeout=2.0) as client:
            while True:
                if task.done():
                    await task
                    raise RuntimeError("扫码浏览器宿主 uvicorn 在健康检查通过前已退出")
                try:
                    response = await client.get(url)
                except httpx.RequestError:
                    await asyncio.sleep(0.05)
                    continue
                if response.status_code == 200:
                    payload = response.json()
                    if (
                        isinstance(payload, dict)
                        and "lockHeld" in payload
                        and payload["lockHeld"] is True
                    ):
                        return payload
                await asyncio.sleep(0.05)


def verify_qr_browser_result(
    result_path: Path,
    *,
    expected_run_id: str,
    expected_base_path: str,
    expected_origin: str,
) -> dict:
    """回验本轮扫码浏览器验收结果，确认 runId、站点、子路径、零页面错与全部检查项通过。"""
    assert result_path.is_file(), f"缺少扫码浏览器验收结果文件：{result_path}"
    payload = json.loads(result_path.read_text(encoding="utf-8"))
    assert isinstance(payload, dict), "result.json 必须为 JSON 对象"
    assert "runId" in payload and payload["runId"] == expected_run_id, (
        f"result.json runId 不匹配：期望 {expected_run_id}"
    )
    assert "basePath" in payload and payload["basePath"] == expected_base_path, (
        f"result.json basePath 不匹配：期望 {expected_base_path}"
    )
    assert "origin" in payload and payload["origin"] == expected_origin, (
        f"result.json origin 不匹配：期望 {expected_origin}"
    )
    server = json.loads(result_path.with_name("server.json").read_text(encoding="utf-8"))
    assert payload["runId"] == server["runId"]
    assert payload.get("buildId") == server["binding"]["buildId"]
    assert payload.get("resourceRunId") == server["binding"]["resourceRunId"]
    assert payload.get("historyMode") == server["historyMode"]
    assert payload.get("status") == "passed" and payload.get("failures") == []
    assert payload["pageErrors"] == [], "扫码浏览器存在未处理页面错误"
    assert payload["checked"] == EXPECTED_QR_CHECKS, "扫码浏览器检查项不完整"
    return payload


@pytest.fixture(scope="module")
def qr_browser_ports():
    values = []
    for _ in range(2):
        with socket.socket() as candidate:
            candidate.bind(("127.0.0.1", 0))
            values.append(candidate.getsockname()[1])
    return values


@pytest.fixture(scope="module")
def system_allowed_origins(qr_browser_ports):
    return [f"http://localhost:{qr_browser_ports[1]}", f"http://127.0.0.1:{qr_browser_ports[1]}"]


@pytest.mark.asyncio(loop_scope="module")
@pytest.mark.skipif(os.environ.get("DUSHAN_QR_BROWSER") != "1", reason="按需启动扫码登录浏览器宿主")
async def test_qr_browser_host(system_app, system_database, qr_browser_ports):
    api_port, web_port = qr_browser_ports
    base_path = resolve_qr_base_path(os.environ.get("DUSHAN_QR_BASE_PATH"))
    python_exe = resolve_qr_python_executable(os.environ.get("DUSHAN_QR_PYTHON"))
    workdir_raw = os.environ.get("DUSHAN_QR_WORKDIR")
    # 启动服务前先校验目录边界与无历史残留，避免端口启动后才发现目录非法或脏文件。
    validate_qr_browser_workdir(workdir_raw)
    resources, database, _ = system_database
    build_id = os.environ["DUSHAN_AUDIT_BUILD_ID"].strip()
    if not build_id:
        raise ValueError("DUSHAN_AUDIT_BUILD_ID 不能为空")
    binding = {
        "instanceToken": uuid4().hex,
        "buildId": build_id,
        "resourceRunId": resources["run_id"],
        "resourceRoot": resources["resource_root"],
        "database": database,
        "mysqlPort": resources["mysql_port"],
        "redisPort": resources["redis_port"],
        "redisRunId": resources["redis_run_id"],
        "redisDb": 0,
    }
    host = Starlette()
    host.mount("/", system_app)
    install_test_binding_middleware(
        host,
        binding_provider=lambda: {
            **binding,
            "lockHeld": system_database.lease.is_held(),
        },
    )
    server = uvicorn.Server(
        uvicorn.Config(
            host,
            host="127.0.0.1",
            port=api_port,
            lifespan="off",
            access_log=False,
            log_level="warning",
            log_config=None,
        )
    )
    task = asyncio.create_task(server.serve())
    try:
        live = await wait_for_qr_server_ready(
            api_port, server=server, task=task, timeout_seconds=20.0
        )
        if live != {**binding, "lockHeld": True}:
            raise RuntimeError("扫码宿主实测绑定与本轮登记不符")
        work, result_path, run_id = prepare_qr_browser_session(
            workdir_raw,
            api_port=api_port,
            web_port=web_port,
            binding=binding,
            admin_password=system_app.state.test_credentials["admin_password"],
            base_path=base_path,
            python_executable=python_exe,
        )
        try:
            async with asyncio.timeout(1800):
                while not result_path.exists() and not (work / "stop.request").exists():
                    await asyncio.sleep(0.3)
        except TimeoutError:
            pytest.fail("扫码浏览器验收未在 30 分钟内完成")
        verify_qr_browser_result(
            result_path,
            expected_run_id=run_id,
            expected_base_path=base_path,
            expected_origin=f"http://localhost:{web_port}",
        )
    finally:
        server.should_exit = True
        try:
            await asyncio.wait_for(task, timeout=15)
        except TimeoutError:
            task.cancel()
            raise TimeoutError("扫码浏览器宿主 uvicorn 退出超时（15s）") from None


def test_qr_browser_session_self_describes_and_rejects_stale_result(tmp_path):
    """验证扫码浏览器宿主自描述 server.json，拒绝残留结果、错 runId 与非法子路径。"""
    from fixtures.resource_ownership import ResourceOwnershipError

    temp_root = tmp_path / "Temp"
    work_dir = temp_root / "qr-run-01"
    work_dir.mkdir(parents=True)

    assert resolve_qr_base_path(None) == "/"
    assert resolve_qr_base_path("/console") == "/console/"
    for bad_base in ("", "   ", "console", "/console?x=1", "/a/../b"):
        with pytest.raises(ValueError):
            resolve_qr_base_path(bad_base)

    with pytest.raises(ValueError, match="不能为空"):
        resolve_qr_python_executable("   ")
    with pytest.raises(FileNotFoundError):
        resolve_qr_python_executable(str(tmp_path / "missing-python.exe"))

    with pytest.raises(ResourceOwnershipError):
        prepare_qr_browser_session(
            str(tmp_path / "outside"),
            api_port=18100,
            web_port=18101,
            binding={"buildId": "build", "resourceRunId": "resources"},
            admin_password="QrPassword!1",
            base_path="/",
            python_executable=sys.executable,
            repo_root=tmp_path,
        )

    stale_result = work_dir / "result.json"
    stale_result.write_text(json.dumps({"checked": ["old"]}), encoding="utf-8")
    with pytest.raises(FileExistsError, match="result.json"):
        prepare_qr_browser_session(
            str(work_dir),
            api_port=18100,
            web_port=18101,
            binding={"buildId": "build", "resourceRunId": "resources"},
            admin_password="QrPassword!1",
            base_path="/console/",
            python_executable=sys.executable,
            repo_root=tmp_path,
        )
    stale_result.unlink()

    _, result_path, run_id = prepare_qr_browser_session(
        str(work_dir),
        api_port=18100,
        web_port=18101,
        binding={"buildId": "build", "resourceRunId": "resources"},
        admin_password="QrPassword!1",
        base_path="/console/",
        python_executable=sys.executable,
        repo_root=tmp_path,
    )
    server_doc = json.loads((work_dir / "server.json").read_text(encoding="utf-8"))
    assert server_doc["runId"] == run_id
    assert server_doc["apiPort"] == 18100
    assert server_doc["webPort"] == 18101
    assert server_doc["basePath"] == "/console/"
    assert Path(server_doc["pythonExecutable"]).resolve() == Path(sys.executable).resolve()
    assert server_doc["adminPassword"] == "QrPassword!1"

    with pytest.raises(AssertionError, match="缺少扫码浏览器验收结果文件"):
        verify_qr_browser_result(
            result_path,
            expected_run_id=run_id,
            expected_base_path="/console/",
            expected_origin="http://localhost:18101",
        )

    valid_checks = EXPECTED_QR_CHECKS
    for bad_payload in (
        {
            "basePath": "/console/",
            "origin": "http://localhost:18101",
            "pageErrors": [],
            "checked": valid_checks,
        },
        {
            "runId": "wrong-run",
            "basePath": "/console/",
            "origin": "http://localhost:18101",
            "pageErrors": [],
            "checked": valid_checks,
        },
        {
            "runId": run_id,
            "basePath": "/",
            "origin": "http://localhost:18101",
            "pageErrors": [],
            "checked": valid_checks,
        },
        {
            "runId": run_id,
            "basePath": "/console/",
            "origin": "http://localhost:18101",
            "pageErrors": ["ReferenceError: x"],
            "checked": valid_checks,
        },
        {
            "runId": run_id,
            "basePath": "/console/",
            "origin": "http://localhost:18101",
            "pageErrors": [],
            "checked": valid_checks[:-1],
        },
    ):
        result_path.write_text(
            json.dumps(
                {
                    "buildId": "build",
                    "resourceRunId": "resources",
                    "historyMode": server_doc["historyMode"],
                    "status": "passed",
                    "failures": [],
                    **bad_payload,
                }
            ),
            encoding="utf-8",
        )
        with pytest.raises(AssertionError):
            verify_qr_browser_result(
                result_path,
                expected_run_id=run_id,
                expected_base_path="/console/",
                expected_origin="http://localhost:18101",
            )

    result_path.write_text(
        json.dumps(
            {
                "runId": run_id,
                "basePath": "/console/",
                "origin": "http://localhost:18101",
                "pageErrors": [],
                "checked": valid_checks,
                "buildId": "build",
                "resourceRunId": "resources",
                "historyMode": server_doc["historyMode"],
                "status": "passed",
                "failures": [],
            }
        ),
        encoding="utf-8",
    )
    verified = verify_qr_browser_result(
        result_path,
        expected_run_id=run_id,
        expected_base_path="/console/",
        expected_origin="http://localhost:18101",
    )
    assert verified["runId"] == run_id
    for change in (
        {"buildId": "obsolete"},
        {"resourceRunId": "other"},
        {"status": "failed"},
        {"historyMode": "other"},
        {"failures": [{"kind": "operation"}]},
        {"checked": list(reversed(valid_checks))},
    ):
        result_path.write_text(json.dumps({**verified, **change}), encoding="utf-8")
        with pytest.raises(AssertionError):
            verify_qr_browser_result(
                result_path,
                expected_run_id=run_id,
                expected_base_path="/console/",
                expected_origin="http://localhost:18101",
            )


@pytest.mark.asyncio
async def test_qr_server_ready_gate_waits_for_http_probe_before_writing_descriptor(tmp_path):
    """验证扫码宿主等待 uvicorn 实际通过绑定探针后才写出 server.json，启动失败时不留脏文件。"""
    from fastapi import FastAPI

    temp_root = tmp_path / "Temp"
    work_dir = temp_root / "qr-ready-01"
    work_dir.mkdir(parents=True)

    # 反例：uvicorn 启动任务提前异常退出时，立即报错且不写出 server.json。
    class _FailingServer:
        started = False

    async def _crash():
        raise RuntimeError("boom")

    crash_task = asyncio.create_task(_crash())
    with pytest.raises(RuntimeError, match="boom"):
        await wait_for_qr_server_ready(
            1, server=_FailingServer(), task=crash_task, timeout_seconds=5.0
        )
    assert not (work_dir / "server.json").exists()

    # 正例：真实本地 uvicorn 监听并通过 /admin-api/__test_binding 探针后才写 server.json。
    probe_app = FastAPI()

    @probe_app.get(TEST_BINDING_PATH)
    async def probe():
        return {"lockHeld": True, "instanceToken": "tok-ready-01"}

    with socket.socket() as sock:
        sock.bind(("127.0.0.1", 0))
        port = sock.getsockname()[1]

    srv = uvicorn.Server(
        uvicorn.Config(
            probe_app,
            host="127.0.0.1",
            port=port,
            lifespan="off",
            ws="none",
            access_log=False,
            log_level="warning",
            log_config=None,
        )
    )
    task = asyncio.create_task(srv.serve())
    try:
        assert not (work_dir / "server.json").exists()
        binding = await wait_for_qr_server_ready(port, server=srv, task=task, timeout_seconds=10.0)
        assert binding["lockHeld"] is True
        prepare_qr_browser_session(
            str(work_dir),
            api_port=port,
            web_port=port + 1,
            binding={"buildId": "build", "resourceRunId": "resources"},
            admin_password="QrPassword!1",
            base_path="/",
            python_executable=sys.executable,
            repo_root=tmp_path,
        )
        assert (work_dir / "server.json").is_file()
    finally:
        srv.should_exit = True
        await asyncio.wait_for(task, timeout=15)
