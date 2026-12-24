import asyncio
import json
import os
import re
import shutil
import socket
import subprocess
import sys
from pathlib import Path
from uuid import uuid4

import pytest
import uvicorn
import yaml

from fixtures.config_factory import ConfigFactory
from fixtures.http_route_coverage import HttpRouteCoverage
from fixtures.resource_ownership import (
    ensure_within_controlled_temp,
    install_test_binding_middleware,
)


def resolve_audit_build_id(repo_root: Path) -> str:
    """解析当前仓库构建标识，供浏览器走查绑定后端构建版本。"""
    if "DUSHAN_AUDIT_BUILD_ID" in os.environ:
        value = os.environ["DUSHAN_AUDIT_BUILD_ID"].strip()
        if not value:
            raise ValueError("DUSHAN_AUDIT_BUILD_ID 显式设置时不能为空")
        return value
    completed = subprocess.run(
        ["git", "rev-parse", "--short=12", "HEAD"],
        cwd=repo_root,
        capture_output=True,
        text=True,
        encoding="utf-8",
        timeout=10,
        check=False,
    )
    if completed.returncode != 0 or not completed.stdout.strip():
        raise RuntimeError(f"无法获取仓库构建提交标识：{completed.stderr.strip()}")
    return completed.stdout.strip()


def resolve_audit_base_path(raw: str | None) -> str:
    """规范化前端部署子路径（如 / 或 /console/），显式空串或非法路径直接报错。"""
    if raw is None:
        return "/"
    value = raw.strip()
    if not value or not value.startswith("/") or any(ch in value for ch in ("?", "#", "\\")):
        raise ValueError(f"DUSHAN_AUDIT_BASE_PATH 非法：{raw!r}")
    if ".." in value.split("/"):
        raise ValueError(f"DUSHAN_AUDIT_BASE_PATH 不能包含 ..：{raw!r}")
    return value if value.endswith("/") else f"{value}/"


def resolve_mysqldump_executable(mysql_bin: str) -> str:
    """从隔离资源清单声明的 mysql_bin 目录解析 mysqldump，不使用本机硬编码路径。"""
    if not isinstance(mysql_bin, str) or not mysql_bin.strip():
        raise ValueError("资源清单缺少有效 mysql_bin 目录")
    mysqldump = shutil.which("mysqldump", path=mysql_bin)
    if mysqldump is None:
        raise FileNotFoundError(f"未在资源清单 mysql_bin ({mysql_bin}) 中找到 mysqldump")
    return mysqldump


def _register_audit_host_handlers(app) -> tuple[list[str], list[dict[str, object]]]:
    """仅向隔离走查宿主注册专用空闲任务处理器与已部署 MQ 消费者，避免删除业务种子。"""
    from injector import InstanceProvider
    from pydantic import BaseModel, ConfigDict

    from framework.starter_job.decorators.job import job
    from framework.starter_job.handler.job_handler import JobHandler
    from framework.starter_mq.definitions.enums.exhausted_policy import ExhaustedPolicy
    from framework.starter_mq.definitions.enums.message_mode import MessageMode
    from framework.starter_mq.model.consumer_definition import ConsumerDefinition
    from framework.starter_mq.model.retry_policy import RetryPolicy
    from framework.starter_mq.public import MQService

    class _AuditEmptyParameters(BaseModel):
        model_config = ConfigDict(strict=True, extra="forbid")

    @job(
        key="qa.audit.job",
        parameters=_AuditEmptyParameters,
        source="module_infra",
        capability="infra.job.log.clean",
    )
    class _AuditPrimaryJobHandler(JobHandler):
        def execute(self, parameters, context):
            return {"ok": True}

    @job(
        key="qa.audit.job.secondary",
        parameters=_AuditEmptyParameters,
        source="module_infra",
        capability="infra.job.log.clean",
    )
    class _AuditSecondaryJobHandler(JobHandler):
        def execute(self, parameters, context):
            return {"ok": True}

    class _AuditMqMessage(BaseModel):
        model_config = ConfigDict(strict=True, extra="forbid")
        marker: str = ""

    application_context = app.state.application_context
    container = application_context.container
    job_handlers = {
        "qa.audit.job": _AuditPrimaryJobHandler,
        "qa.audit.job.secondary": _AuditSecondaryJobHandler,
    }
    for key, handler in job_handlers.items():
        if key not in app.state.job.registry.handlers:
            app.state.job.registry.handlers[key] = handler
        if handler not in container._instances:
            instance = handler()
            container._instances[handler] = instance
            container._injector.binder.bind(handler, to=InstanceProvider(instance))

    with application_context.execution():
        mq_service = container.get(MQService)
    existing_keys = {item.key for item in mq_service.declarations}
    extra_consumers = [
        ConsumerDefinition(
            key="qa.audit.consumer",
            destination="qa:audit",
            mode=MessageMode.STREAM,
            message=_AuditMqMessage,
            group="qa-audit-primary",
            retry=RetryPolicy(count=1, delay_seconds=1.0, backoff=2.0, max_delay_seconds=30.0),
            exhausted=ExhaustedPolicy.DEAD_LETTER,
            session_policy=None,
            workload_capabilities=frozenset({"system.mail.send"}),
        ),
        ConsumerDefinition(
            key="qa.audit.consumer.secondary",
            destination="qa:audit:secondary",
            mode=MessageMode.STREAM,
            message=_AuditMqMessage,
            group="qa-audit-secondary",
            retry=RetryPolicy(count=2, delay_seconds=1.0, backoff=2.0, max_delay_seconds=30.0),
            exhausted=ExhaustedPolicy.DEAD_LETTER,
            session_policy=None,
            workload_capabilities=frozenset({"system.mail.send"}),
        ),
    ]
    additions = tuple(item for item in extra_consumers if item.key not in existing_keys)
    mq_service.declarations = (*mq_service.declarations, *additions)
    return list(job_handlers.keys()), [
        {"key": item.key, "topic": item.destination, "retryCount": item.retry.count}
        for item in extra_consumers
    ]


def _build_audit_host_values(
    resources: dict,
    database: str,
    origins: list[str],
    mysqldump_exe: str,
    backup_dir: Path,
) -> dict:
    values = ConfigFactory.values()
    ConfigFactory.merge(
        values,
        {
            "modules": {"enabled": ["framework", "system", "infra"]},
            "server": {"reload": False},
            "log": {"enable_file_overall": False, "console_level": "WARNING"},
            "expression": {"enabled": True},
            "page": {"fetch_all_enabled": True},
            "config": {
                "reload_enabled": True,
                "models": {
                    "database": {
                        "enabled": True,
                        "health_check_enabled": False,
                        "dynamic_enabled": True,
                        "id_strategy": "snowflake",
                        "snowflake_machine_id": 927,
                        "sources": [
                            {
                                "name": "primary",
                                "url": f"mysql+aiomysql://root@127.0.0.1:{resources['mysql_port']}/{database}?charset=utf8mb4",
                                "role": "primary",
                                "weight": 100,
                                "pool": None,
                                "tls": None,
                            }
                        ],
                    },
                    "cache": {
                        "enabled": True,
                        "host": "127.0.0.1",
                        "port": resources["redis_port"],
                    },
                    "security": {
                        "enabled": True,
                        "permission_cache_enabled": True,
                        "bizlog_enabled": True,
                    },
                    "data_permission": {"enabled": True, "cache_enabled": True},
                    "protection": {"enabled": True},
                    "ip": {"enabled": True, "online_enabled": False},
                    "system": {
                        "user_register_enabled": False,
                        "workload_credential": uuid4().hex + uuid4().hex,
                        "default_password": "QAImported123!",
                        "sms_callback_token": uuid4().hex + uuid4().hex,
                        "message_signing_key": uuid4().hex + uuid4().hex,
                        "refresh_cookie_secure": False,
                        "allowed_origins": origins,
                    },
                    "job": {
                        "enabled": True,
                        "owner_enabled": True,
                        "poll_seconds": 0.1,
                        "reconciliation_seconds": 0.5,
                    },
                    "mq": {"enabled": True, "signing_secret": uuid4().hex + uuid4().hex},
                    "websocket": {
                        "enabled": True,
                        "signing_secret": uuid4().hex + uuid4().hex,
                        "allowed_origins": origins,
                    },
                    "infra_backup": {
                        "enabled": True,
                        "executable": mysqldump_exe,
                        "output_directory": str(backup_dir),
                    },
                },
            },
        },
    )
    return values


@pytest.mark.asyncio(loop_scope="module")
async def test_frontend_audit_host_lifespan_registers_audit_handlers(infra_database, tmp_path):
    """在真实隔离库与 Redis 上完整执行走查宿主 lifespan 启停，确认专用任务与 MQ 声明注册生效。"""
    from datetime import UTC, datetime

    from framework.starter_di.definitions.constants.di_error_codes import DiErrorCodes
    from framework.starter_di.exception.di_exception import DiException
    from framework.starter_job.model.job_definition import JobDefinition
    from framework.starter_mq.public import MQService
    from module_infra.service.mq.mq_definition_service import MqDefinitionService
    from server.starter_server import StarterServer

    resources, database, _ = infra_database
    mysqldump_exe = resolve_mysqldump_executable(resources["mysql_bin"])
    values = _build_audit_host_values(
        resources,
        database,
        ["http://localhost:5777"],
        mysqldump_exe,
        tmp_path / "backups",
    )
    folder = tmp_path / "config"
    folder.mkdir(exist_ok=True)
    (folder / "application.yaml").write_text(
        yaml.safe_dump(values, allow_unicode=True), encoding="utf-8"
    )
    app = StarterServer.create_app(base_dir=folder, app_env="dev", environ={})
    async with asyncio.timeout(60):
        async with app.router.lifespan_context(app):
            with pytest.raises(DiException) as exc_info:
                app.state.application_context.container.get(MQService)
            assert exc_info.value.error_code == DiErrorCodes.CONTEXT_MISSING
            job_keys, consumer_docs = _register_audit_host_handlers(app)
            assert job_keys == ["qa.audit.job", "qa.audit.job.secondary"]
            assert [item["key"] for item in consumer_docs] == [
                "qa.audit.consumer",
                "qa.audit.consumer.secondary",
            ]
            with app.state.application_context.execution():
                container = app.state.application_context.container
                for key in job_keys:
                    handler_cls = app.state.job.registry.handlers[key]
                    resolved = container.get(handler_cls)
                    assert isinstance(resolved, handler_cls)
                    assert resolved.execute(None, None) == {"ok": True}
                    app.state.job.registry.validate(
                        JobDefinition(
                            id=f"probe-{key}",
                            handler_key=key,
                            parameters={},
                            cron="0 0 1 1 *",
                            enabled=True,
                            revision=uuid4().hex,
                            effective_at=datetime.now(UTC),
                            max_instances=1,
                            timeout_seconds=30.0,
                            max_retries=0,
                            retry_seconds=1.0,
                            retry_backoff=1.0,
                            stop_after_failure=False,
                        )
                    )
                mq_service = container.get(MQService)
                assert {item.key for item in mq_service.declarations} >= {
                    "qa.audit.consumer",
                    "qa.audit.consumer.secondary",
                }
                mq_definition_service = container.get(MqDefinitionService)
                registered = await mq_definition_service.get_registered_consumers()
                by_key = {item.key: item.topic for item in registered}
                assert by_key["qa.audit.consumer"] == "qa:audit"
                assert by_key["qa.audit.consumer.secondary"] == "qa:audit:secondary"


@pytest.mark.asyncio(loop_scope="module")
@pytest.mark.skipif(os.environ.get("DUSHAN_FRONTEND_AUDIT") != "1", reason="完整浏览器测试宿主")
async def test_frontend_audit_host(infra_database, monkeypatch):
    from module_system.framework.mail.client.smtp_mail_client import SmtpMailClient
    from module_system.framework.sms.client.providers.aliyun_sms_client import AliyunSmsClient
    from module_system.framework.sms.enums.sms_template_audit_status_enum import (
        SmsTemplateAuditStatusEnum,
    )
    from module_system.framework.sms.model.sms_send_resp_dto import SmsSendRespDTO
    from module_system.framework.sms.model.sms_template_resp_dto import SmsTemplateRespDTO
    from server.starter_server import StarterServer

    if "DUSHAN_AUDIT_WORKDIR" not in os.environ:
        raise ValueError("缺少 DUSHAN_AUDIT_WORKDIR 环境变量")
    repo_root = Path(__file__).resolve().parents[2]
    work = ensure_within_controlled_temp(
        Path(os.environ["DUSHAN_AUDIT_WORKDIR"]),
        repo_root=repo_root,
        label="DUSHAN_AUDIT_WORKDIR",
    )
    work.mkdir(parents=True, exist_ok=True)
    resources, database, connection = infra_database
    mysqldump_exe = resolve_mysqldump_executable(resources["mysql_bin"])
    build_id = resolve_audit_build_id(repo_root)
    base_path = resolve_audit_base_path(os.environ.get("DUSHAN_AUDIT_BASE_PATH"))
    audit_run_id = uuid4().hex
    instance_token = uuid4().hex

    def port():
        with socket.socket() as candidate:
            candidate.bind(("127.0.0.1", 0))
            return candidate.getsockname()[1]

    api_port, web_port, dev_port = port(), port(), port()
    origin = f"http://localhost:{web_port}"
    origins = [origin, f"http://localhost:{dev_port}"]

    def write_audit_json(name: str, value: object) -> None:
        temp = work / f".{name}.{uuid4().hex}.tmp"
        temp.write_text(json.dumps(value), encoding="utf-8")
        os.replace(temp, work / name)

    messages = []

    async def smtp(reader, writer):
        writer.write(b"220 qa.local ESMTP\r\n")
        await writer.drain()
        while line := await reader.readline():
            command = line.split(b" ", 1)[0].strip().upper()
            if command in {b"EHLO", b"HELO"}:
                writer.write(b"250-qa.local\r\n250-AUTH PLAIN\r\n250 8BITMIME\r\n")
            elif command == b"AUTH":
                writer.write(b"235 Authentication successful\r\n")
            elif command == b"DATA":
                writer.write(b"354 End with dot\r\n")
                await writer.drain()
                payload = await reader.readuntil(b"\r\n.\r\n")
                messages.append({"recipientMatched": b"recipient@example.com" in payload})
                write_audit_json("mail-inbox.json", messages)
                writer.write(b"250 queued as qa-message\r\n")
            elif command == b"QUIT":
                writer.write(b"221 Bye\r\n")
                await writer.drain()
                break
            else:
                writer.write(b"250 OK\r\n")
            await writer.drain()
        writer.close()
        await writer.wait_closed()

    smtp_server = await asyncio.start_server(smtp, "127.0.0.1", 0)
    smtp_port = smtp_server.sockets[0].getsockname()[1]
    original_send = SmtpMailClient._send_message

    async def local_mail(account, *args):
        assert account.host == "127.0.0.1" and account.port == smtp_port, "仅允许本地SMTP测试接收器"
        return await original_send(account, *args)

    sms_messages = []

    async def local_sms(
        self, send_log_id, mobile, api_template_id, template_params, *, on_request_started
    ):
        await on_request_started()
        sms_messages.append(
            {
                "logId": str(send_log_id),
                "mobileMatched": mobile == "13900139009",
                "codeMatched": "code" in template_params and template_params["code"] == "975310",
            }
        )
        write_audit_json("sms-inbox.json", sms_messages)
        return SmsSendRespDTO(
            success=True,
            api_request_id="qa-request",
            serial_no="qa-sms",
            api_code="OK",
            api_msg="本地测试适配器",
        )

    async def local_template(self, api_template_id):
        return SmsTemplateRespDTO(
            id=api_template_id,
            content="测试 {code}",
            audit_status=SmsTemplateAuditStatusEnum.SUCCESS.code,
        )

    monkeypatch.setattr(SmtpMailClient, "_send_message", local_mail)
    monkeypatch.setattr(AliyunSmsClient, "send_sms", local_sms)
    monkeypatch.setattr(AliyunSmsClient, "get_sms_template", local_template)
    values = _build_audit_host_values(
        resources,
        database,
        origins,
        mysqldump_exe,
        work / "backups",
    )
    folder = work / "config"
    folder.mkdir(exist_ok=True)
    (folder / "application.yaml").write_text(
        yaml.safe_dump(values, allow_unicode=True), encoding="utf-8"
    )
    with connection.cursor() as cursor:
        for table in ["system_sms_channel", "system_mail_account", "system_social_client"]:
            cursor.execute(f"SELECT COUNT(*) FROM {table}")
            assert cursor.fetchone()[0] == 0, f"测试初始化库存在外部渠道配置：{table}"
        cursor.execute("SELECT id,config FROM infra_file_config")
        for identifier, config in cursor.fetchall():
            data = json.loads(config) if isinstance(config, str) else config
            data["domain"] = origin
            cursor.execute(
                "UPDATE infra_file_config SET config=%s WHERE id=%s", (json.dumps(data), identifier)
            )
        cursor.execute(
            "CREATE TABLE qa_codegen_record (id BIGINT PRIMARY KEY, name VARCHAR(50) NOT NULL COMMENT '名称', creator VARCHAR(64) NOT NULL DEFAULT '', create_time DATETIME NOT NULL DEFAULT CURRENT_TIMESTAMP, updater VARCHAR(64) NOT NULL DEFAULT '', update_time DATETIME NOT NULL DEFAULT CURRENT_TIMESTAMP, deleted TINYINT NOT NULL DEFAULT 0) COMMENT='浏览器测试表'"
        )
    app = StarterServer.create_app(base_dir=folder, app_env="dev", environ={})
    install_test_binding_middleware(
        app,
        binding_provider=lambda: {
            "auditRunId": audit_run_id,
            "instanceToken": instance_token,
            "buildId": build_id,
            "basePath": base_path,
            "resourceRunId": resources["run_id"],
            "resourceRoot": resources["resource_root"],
            "origin": origin,
            "apiPort": api_port,
            "webPort": web_port,
            "devPort": dev_port,
            "database": database,
            "mysqlPort": resources["mysql_port"],
            "redisPort": resources["redis_port"],
            "redisRunId": resources["redis_run_id"],
            "redisDb": 0,
            "lockHeld": infra_database.lease.is_held(),
        },
    )
    app.add_middleware(HttpRouteCoverage)
    async with app.router.lifespan_context(app):
        audit_job_handlers, audit_mq_consumers = _register_audit_host_handlers(app)
        HttpRouteCoverage.register(app)
        server = uvicorn.Server(
            uvicorn.Config(
                app,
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
            async with asyncio.timeout(20):
                while not server.started:
                    await asyncio.sleep(0.1)
            server_json_path = work / "server.json"
            server_json_tmp = work / f".server.{os.getpid()}.tmp.json"
            server_json_tmp.write_text(
                json.dumps(
                    {
                        "auditRunId": audit_run_id,
                        "instanceToken": instance_token,
                        "buildId": build_id,
                        "basePath": base_path,
                        "pythonExecutable": sys.executable,
                        "resourceRunId": resources["run_id"],
                        "resourceRoot": resources["resource_root"],
                        "resourceManifest": resources["manifest_path"],
                        "workDir": str(work),
                        "apiPort": api_port,
                        "webPort": web_port,
                        "devPort": dev_port,
                        "origin": origin,
                        "database": database,
                        "mysqlPort": resources["mysql_port"],
                        "redisPort": resources["redis_port"],
                        "redisRunId": resources["redis_run_id"],
                        "redisDb": 0,
                        "smtpPort": smtp_port,
                        "adminPassword": infra_database.credentials["admin_password"],
                        "auditJobHandlers": audit_job_handlers,
                        "auditMqConsumers": audit_mq_consumers,
                    }
                ),
                encoding="utf-8",
            )
            server_json_tmp.chmod(0o600)
            os.replace(server_json_tmp, server_json_path)
            async with asyncio.timeout(6 * 60 * 60):
                while not (work / "stop.json").exists():
                    await asyncio.sleep(0.5)
                    HttpRouteCoverage.save(work / "route-coverage.json")
                    mq = app.state.mq
                    job = app.state.job
                    write_audit_json(
                        "runtime-state.json",
                        {
                            "mq": {
                                "phase": mq.phase,
                                "paused": sorted(mq.paused),
                                "errors": mq.resources()["background_error_types"],
                                "recovering": mq.resources()["recovering_consumers"],
                                "actors": {
                                    key: {
                                        "done": actor.done(),
                                        "cancelled": actor.cancelled(),
                                        "stack": [
                                            {
                                                "function": frame.f_code.co_name,
                                                "line": frame.f_lineno,
                                            }
                                            for frame in actor.get_stack()
                                        ],
                                    }
                                    for key, actor in mq.actors.items()
                                },
                            },
                            "job": {
                                "phase": job.phase,
                                "owner": job.owner,
                                "accepting": job.accepting,
                                "failure": None
                                if job.failure is None
                                else type(job.failure).__name__,
                                "counts": dict(job.counts),
                            },
                        },
                    )
        finally:
            cleanup_errors: list[BaseException] = []
            try:
                server.should_exit = True
                try:
                    await asyncio.wait_for(task, timeout=15)
                except TimeoutError as error:
                    task.cancel()
                    cleanup_errors.append(TimeoutError("走查宿主 uvicorn 退出超时（15s）"))
                    del error
                except BaseException as error:
                    cleanup_errors.append(error)
            finally:
                try:
                    HttpRouteCoverage.save(work / "route-coverage.json")
                except BaseException as error:
                    cleanup_errors.append(error)
                try:
                    smtp_server.close()
                    await asyncio.wait_for(smtp_server.wait_closed(), timeout=15)
                except BaseException as error:
                    cleanup_errors.append(error)
            if cleanup_errors:
                raise BaseExceptionGroup("走查宿主收尾清理失败", cleanup_errors)


def test_browser_audit_and_qr_scripts_verify_site_binding_and_cancel_clear(tmp_path):
    """用本地替身站点与无头浏览器证明：错站点零点击、外置站点描述被拒、普通走查取消清空零 FLUSHDB。"""
    import http.server
    import shutil
    import subprocess
    import threading

    repo_root = Path(__file__).resolve().parents[2]
    run_mjs = repo_root / "dushan-test/tools/frontend-audit/run.mjs"
    qr_mjs = repo_root / "dushan-test/tools/qr-login-browser.mjs"
    node_exe = shutil.which("node")
    assert node_exe is not None, "测试需要 node 可执行文件"

    playwright_entry = os.environ.get("PLAYWRIGHT_ENTRY")
    if playwright_entry is None:
        candidate = (
            repo_root
            / "dushan-frontend/node_modules/.pnpm/playwright@1.60.0/node_modules/playwright/index.mjs"
        )
        if candidate.is_file():
            playwright_entry = str(candidate)

    temp_root = tmp_path / "Temp"
    res_root = temp_root / "test-resources"
    lock_dir = res_root / "locks"
    work_dir = temp_root / "audit-work"
    qr_work_dir = temp_root / "qr-login-production/browser"
    for folder in (lock_dir, work_dir, qr_work_dir):
        folder.mkdir(parents=True)

    run_id = "run_browser_binding_01"
    audit_run_id = "audit_run_binding_01"
    instance_token = "instance_token_binding_01"
    redis_run_id = "redis_run_binding_01"

    manifest_path = res_root / "resources.json"
    manifest_path.write_text(
        json.dumps(
            {
                "schema_version": 2,
                "run_id": run_id,
                "resource_root": str(res_root),
                "lock_dir": str(lock_dir),
                "mysql_bin": str(tmp_path),
                "mysql_datadir": str(res_root / "mysql/data"),
                "mysql_pid_file": str(res_root / "mysql/mysqld.pid"),
                "mysql_port": 39881,
                "mysql_pid": 4001,
                "mysql_server_uuid": "mysql-browser-uuid",
                "redis_dir": str(res_root / "redis"),
                "redis_dir_resolved": str(res_root / "redis"),
                "redis_port": 39882,
                "redis_pid": 34002,
                "redis_server_pid": 4002,
                "redis_run_id": redis_run_id,
                "allowed_redis_dbs": [0],
            }
        ),
        encoding="utf-8",
    )
    (lock_dir / "redis-db-0.lock").write_text(
        json.dumps(
            {
                "lock_token": "tok_browser_01",
                "run_id": run_id,
                "resource_root": str(res_root),
                "pid": os.getpid(),
            }
        ),
        encoding="utf-8",
    )

    def build_page_html(dialog_mode: str) -> str:
        if dialog_mode == "alertdialog":
            dialog_markup = """    <div
      id="clear-dialog"
      role="alertdialog"
      aria-labelledby="clear-dialog-title"
      style="display:none"
    >
      <h2 id="clear-dialog-title">清空当前 Redis 库</h2>
      <div>
        <p>该操作会对连接【default (DB 0)】执行 FLUSHDB，清空该库全部 key（不影响其他连接）。请输入 CLEAR 确认。</p>
        <input type="text" id="clear-input" placeholder="请输入 CLEAR" />
      </div>
      <button type="button" id="cancel-btn">取消</button>
      <button type="button" id="confirm-btn">清空</button>
    </div>"""
        else:
            dialog_markup = """    <div id="clear-dialog" class="el-message-box" style="display:none">
      <p>该操作会对连接【default (DB 0)】执行 FLUSHDB，清空该库全部 key（不影响其他连接）。请输入 CLEAR 确认。</p>
      <input type="text" id="clear-input" placeholder="请输入 CLEAR" />
      <button type="button" id="cancel-btn">取消</button>
      <button type="button" id="confirm-btn">清空</button>
    </div>"""
        return f"""<!doctype html>
<html>
  <head><meta charset="utf-8"><title>Stub Audit Site</title></head>
  <body>
    <div id="app"></div>
    <section id="login-view">
      <input type="text" placeholder="请输入用户名" />
      <input type="password" placeholder="密码" />
      <button type="button" id="login-btn">login</button>
    </section>
    <main id="__vben_main_content" style="display:none">
      <button type="button" id="clear-btn">清空当前库</button>
    </main>
{dialog_markup}
    <script>
      const route = {{ value: {{ path: '/' }} }};
      function syncRoute() {{
        const raw = window.location.hash.startsWith('#') ? window.location.hash.slice(1) : '/';
        route.value.path = raw || '/';
        const onAuth = route.value.path.startsWith('/auth/');
        document.querySelector('#login-view').style.display = onAuth ? 'block' : 'none';
        document.querySelector('#__vben_main_content').style.display = onAuth ? 'none' : 'block';
      }}
      window.addEventListener('hashchange', syncRoute);
      syncRoute();
      document.querySelector('#app').__vue_app__ = {{
        config: {{ globalProperties: {{ $router: {{ currentRoute: route }} }} }}
      }};
      document.querySelector('#login-btn').addEventListener('click', async () => {{
        const username = document.querySelector('input[placeholder="请输入用户名"]').value;
        const password = document.querySelector('input[placeholder="密码"]').value;
        await fetch('/admin-api/system/auth/login', {{
          method: 'POST',
          headers: {{ 'Content-Type': 'application/json' }},
          body: JSON.stringify({{ username, password }}),
        }});
        window.location.hash = '#/home';
        syncRoute();
      }});
      const dialog = document.querySelector('#clear-dialog');
      document.querySelector('#clear-btn').addEventListener('click', () => {{
        fetch('/__stub_event?kind=click_clear_all');
        dialog.style.display = 'block';
      }});
      document.querySelector('#cancel-btn').addEventListener('click', () => {{
        fetch('/__stub_event?kind=click_cancel');
        dialog.style.display = 'none';
      }});
      document.querySelector('#confirm-btn').addEventListener('click', async () => {{
        fetch('/__stub_event?kind=click_confirm');
        await fetch('/admin-api/infra/cache/monitor/clear-cache-all?dbName=default&confirmation=CLEAR', {{ method: 'DELETE' }});
        dialog.style.display = 'none';
      }});
    </script>
  </body>
</html>
"""

    state = {
        "site_binding": {},
        "direct_binding": {},
        "site_binding_is_html": False,
        "dialog_mode": "alertdialog",
        "page_loads": 0,
        "clear_all_calls": 0,
        "events": [],
    }

    def start_stub_server(role: str):
        class Handler(http.server.BaseHTTPRequestHandler):
            def log_message(self, fmt, *args):
                pass

            def do_GET(self):
                if self.path == "/openapi.json":
                    payload = b'{"paths": {"/admin-api/system/auth/login": {"post": {}}}}'
                    self.send_response(200)
                    self.send_header("Content-Type", "application/json")
                    self.send_header("Content-Length", str(len(payload)))
                    self.end_headers()
                    self.wfile.write(payload)
                    return
                if self.path == "/admin-api/__test_binding":
                    if role == "site" and state["site_binding_is_html"]:
                        payload = b"<html>SPA fallback</html>"
                        self.send_response(200)
                        self.send_header("Content-Type", "text/html; charset=utf-8")
                        self.send_header("Content-Length", str(len(payload)))
                        self.end_headers()
                        self.wfile.write(payload)
                        return
                    data = state["site_binding"] if role == "site" else state["direct_binding"]
                    status = 200 if data.get("lockHeld", True) else 409
                    payload = json.dumps(data).encode("utf-8")
                    self.send_response(status)
                    self.send_header("Content-Type", "application/json; charset=utf-8")
                    self.send_header("Content-Length", str(len(payload)))
                    self.end_headers()
                    self.wfile.write(payload)
                    return
                if self.path == "/admin-api/system/auth/get-permission-info":
                    payload = json.dumps(
                        {
                            "code": 0,
                            "data": {"user": {"id": "75", "username": "admin"}, "menus": []},
                        }
                    ).encode("utf-8")
                    self.send_response(200)
                    self.send_header("Content-Type", "application/json; charset=utf-8")
                    self.send_header("Content-Length", str(len(payload)))
                    self.end_headers()
                    self.wfile.write(payload)
                    return
                if self.path.startswith("/__stub_event?kind="):
                    state["events"].append(self.path.split("=", 1)[1])
                    self.send_response(204)
                    self.end_headers()
                    return
                state["page_loads"] += 1
                payload = build_page_html(state["dialog_mode"]).encode("utf-8")
                self.send_response(200)
                self.send_header("Content-Type", "text/html; charset=utf-8")
                self.send_header("Content-Length", str(len(payload)))
                self.end_headers()
                self.wfile.write(payload)

            def do_POST(self):
                content_len = int(self.headers.get("Content-Length", "0"))
                raw_body = self.rfile.read(content_len) if content_len > 0 else b""
                if self.path == "/admin-api/system/auth/login":
                    body = json.loads(raw_body.decode("utf-8")) if raw_body else {}
                    password = body.get("password")
                    state.setdefault("login_passwords", []).append(password)
                    if password == stub_admin_password:
                        payload = json.dumps(
                            {
                                "code": 0,
                                "data": {"accessToken": "stub-access-token", "userId": "75"},
                            }
                        ).encode("utf-8")
                    else:
                        payload = json.dumps({"code": 401, "message": "口令不匹配"}).encode("utf-8")
                    self.send_response(200)
                    self.send_header("Content-Type", "application/json; charset=utf-8")
                    self.send_header("Content-Length", str(len(payload)))
                    self.end_headers()
                    self.wfile.write(payload)
                    return
                self.send_response(404)
                self.end_headers()

            def do_DELETE(self):
                if self.path.split("?", 1)[0] == "/admin-api/infra/cache/monitor/clear-cache-all":
                    state["clear_all_calls"] += 1
                    payload = json.dumps({"code": 0, "data": True}).encode("utf-8")
                    self.send_response(200)
                    self.send_header("Content-Type", "application/json; charset=utf-8")
                    self.send_header("Content-Length", str(len(payload)))
                    self.end_headers()
                    self.wfile.write(payload)
                    return
                self.send_response(404)
                self.end_headers()

        srv = http.server.ThreadingHTTPServer(("127.0.0.1", 0), Handler)
        thread = threading.Thread(target=srv.serve_forever, daemon=True)
        thread.start()
        return srv, srv.server_address[1]

    stub_admin_password = "StubAdmin!999"
    site_srv, web_port = start_stub_server("site")
    api_srv, api_port = start_stub_server("direct")
    try:
        origin = f"http://localhost:{web_port}"
        valid_binding = {
            "auditRunId": audit_run_id,
            "instanceToken": instance_token,
            "buildId": "build_binding_01",
            "basePath": "/",
            "resourceRunId": run_id,
            "resourceRoot": str(res_root),
            "origin": origin,
            "apiPort": api_port,
            "webPort": web_port,
            "database": "infra_browser_stub",
            "mysqlPort": 39881,
            "redisPort": 39882,
            "redisRunId": redis_run_id,
            "redisDb": 0,
            "lockHeld": True,
        }
        server_doc = {
            **valid_binding,
            "resourceManifest": str(manifest_path),
            "workDir": str(work_dir),
            "adminPassword": stub_admin_password,
        }
        (work_dir / "server.json").write_text(json.dumps(server_doc), encoding="utf-8")
        (qr_work_dir / "server.json").write_text(
            json.dumps(
                {
                    "runId": "qr_run_binding_01",
                    "binding": valid_binding,
                    "historyMode": "history",
                    "apiPort": api_port,
                    "webPort": web_port,
                    "basePath": "/",
                    "adminPassword": stub_admin_password,
                }
            ),
            encoding="utf-8",
        )

        base_env = dict(
            os.environ,
            DUSHAN_AUDIT_WORKDIR=str(work_dir),
            DUSHAN_AUDIT_CASE_FILTER="缓存管理",
            TEMP=str(tmp_path),
            TMP=str(tmp_path),
            TMPDIR=str(tmp_path),
        )
        base_env.pop("DUSHAN_AUDIT_SERVER", None)
        if playwright_entry is not None:
            base_env["PLAYWRIGHT_ENTRY"] = playwright_entry

        # 反例 1：站点代理指向另一实例（instanceToken 不符），浏览器启动前即拒绝，零加载零点击。
        state["direct_binding"] = dict(valid_binding)
        state["site_binding"] = {**valid_binding, "instanceToken": "foreign-backend-token"}
        state["site_binding_is_html"] = False
        wrong_site = subprocess.run(
            [node_exe, str(run_mjs), "primary-finish"],
            cwd=tmp_path,
            env=base_env,
            capture_output=True,
            text=True,
            encoding="utf-8",
            timeout=30,
        )
        assert wrong_site.returncode != 0
        assert "instanceToken" in wrong_site.stderr
        assert state["page_loads"] == 0 and state["events"] == [] and state["clear_all_calls"] == 0

        # 反例 2：站点对 /admin-api/__test_binding 返回 SPA HTML，拒绝且零点击。
        state["site_binding_is_html"] = True
        spa_fallback = subprocess.run(
            [node_exe, str(run_mjs), "primary-finish"],
            cwd=tmp_path,
            env=base_env,
            capture_output=True,
            text=True,
            encoding="utf-8",
            timeout=30,
        )
        assert spa_fallback.returncode != 0
        assert "JSON" in spa_fallback.stderr
        assert state["page_loads"] == 0 and state["events"] == [] and state["clear_all_calls"] == 0

        # 反例 3：外部 DUSHAN_AUDIT_SERVER 越出工作目录时拒绝且零点击。
        outside_server = tmp_path / "external-server.json"
        outside_server.write_text(json.dumps(server_doc), encoding="utf-8")
        state["site_binding_is_html"] = False
        state["site_binding"] = dict(valid_binding)
        outside_env = dict(base_env, DUSHAN_AUDIT_SERVER=str(outside_server))
        outside_run = subprocess.run(
            [node_exe, str(run_mjs), "primary-finish"],
            cwd=tmp_path,
            env=outside_env,
            capture_output=True,
            text=True,
            encoding="utf-8",
            timeout=30,
        )
        assert outside_run.returncode != 0
        assert "越出允许目录" in outside_run.stderr
        assert state["page_loads"] == 0 and state["events"] == [] and state["clear_all_calls"] == 0

        # 反例 4：扫码脚本面对错误站点（代理指向另一实例）零加载零点击。
        state["site_binding"] = {**valid_binding, "instanceToken": "other-qr-backend"}
        wrong_qr = subprocess.run(
            [node_exe, str(qr_mjs)],
            cwd=tmp_path,
            env=base_env,
            capture_output=True,
            text=True,
            encoding="utf-8",
            timeout=30,
        )
        assert wrong_qr.returncode != 0
        assert "instanceToken" in wrong_qr.stderr
        assert state["page_loads"] == 0 and state["events"] == []

        # 反例 5：扫码脚本面对双端缺失或纯空白必有字段（防止 undefined === undefined 或 "   " 放行）拒绝且零加载。
        for bad_binding in (
            {k: v for k, v in valid_binding.items() if k != "resourceRunId"},
            {**valid_binding, "resourceRunId": "   "},
        ):
            state["direct_binding"] = dict(bad_binding)
            state["site_binding"] = dict(bad_binding)
            missing_field_qr = subprocess.run(
                [node_exe, str(qr_mjs)],
                cwd=tmp_path,
                env=base_env,
                capture_output=True,
                text=True,
                encoding="utf-8",
                timeout=30,
            )
            assert missing_field_qr.returncode != 0
            assert "resourceRunId" in missing_field_qr.stderr
            assert state["page_loads"] == 0 and state["events"] == []

        # 反例 6：delete-matrix 阶段面对错误站点在启动浏览器前即拒绝，零加载零点击。
        state["direct_binding"] = dict(valid_binding)
        state["site_binding"] = {**valid_binding, "instanceToken": "foreign-delete-backend"}
        wrong_delete_site = subprocess.run(
            [node_exe, str(run_mjs), "delete-matrix"],
            cwd=tmp_path,
            env=base_env,
            capture_output=True,
            text=True,
            encoding="utf-8",
            timeout=30,
        )
        assert wrong_delete_site.returncode != 0
        assert "instanceToken" in wrong_delete_site.stderr
        assert state["page_loads"] == 0 and state["events"] == []

        # 反例 6b：server.json 缺少 adminPassword 时，两份浏览器脚本均在启动前直接报错且零加载。
        (work_dir / "server.json").write_text(
            json.dumps({k: v for k, v in server_doc.items() if k != "adminPassword"}),
            encoding="utf-8",
        )
        missing_pwd_audit = subprocess.run(
            [node_exe, str(run_mjs), "primary-finish"],
            cwd=tmp_path,
            env=base_env,
            capture_output=True,
            text=True,
            encoding="utf-8",
            timeout=30,
        )
        assert missing_pwd_audit.returncode != 0
        assert "adminPassword" in missing_pwd_audit.stderr
        assert state["page_loads"] == 0
        (work_dir / "server.json").write_text(json.dumps(server_doc), encoding="utf-8")

        (qr_work_dir / "server.json").write_text(
            json.dumps({"runId": "qr_run_binding_01", "apiPort": api_port, "webPort": web_port}),
            encoding="utf-8",
        )
        missing_pwd_qr = subprocess.run(
            [node_exe, str(qr_mjs)],
            cwd=tmp_path,
            env=base_env,
            capture_output=True,
            text=True,
            encoding="utf-8",
            timeout=30,
        )
        assert missing_pwd_qr.returncode != 0
        assert "adminPassword" in missing_pwd_qr.stderr
        assert state["page_loads"] == 0
        (qr_work_dir / "server.json").write_text(
            json.dumps(
                {
                    "runId": "qr_run_binding_01",
                    "binding": valid_binding,
                    "historyMode": "history",
                    "apiPort": api_port,
                    "webPort": web_port,
                    "basePath": "/",
                    "adminPassword": stub_admin_password,
                }
            ),
            encoding="utf-8",
        )

        # 正例：真实 alertdialog 结构下普通走查校验清空当前库确认弹窗并点击取消，零 clear-cache-all。
        if playwright_entry is not None:
            state["site_binding"] = dict(valid_binding)
            state["direct_binding"] = dict(valid_binding)
            state["dialog_mode"] = "alertdialog"
            normal_run = subprocess.run(
                [node_exe, str(run_mjs), "primary-finish"],
                cwd=tmp_path,
                env=base_env,
                capture_output=True,
                text=True,
                encoding="utf-8",
                timeout=60,
            )
            assert normal_run.returncode == 0, normal_run.stdout + normal_run.stderr
            assert state["login_passwords"] == [stub_admin_password]
            assert state["clear_all_calls"] == 0
            assert "click_clear_all" in state["events"]
            assert "click_cancel" in state["events"]
            assert "click_confirm" not in state["events"]
            assert (work_dir / "browser/primary-finish/clear-all-cancelled.txt").is_file()

            # 反例 7：替身页仅渲染旧 .el-message-box 而非 alertdialog 时，用例必须失败且零清库。
            state["events"].clear()
            state["dialog_mode"] = "el_message_box"
            legacy_dialog_run = subprocess.run(
                [
                    node_exe,
                    str(run_mjs),
                    "primary-finish",
                    "primary-finish-legacy-dialog",
                ],
                cwd=tmp_path,
                env=base_env,
                capture_output=True,
                text=True,
                encoding="utf-8",
                timeout=60,
            )
            assert legacy_dialog_run.returncode != 0
            assert state["clear_all_calls"] == 0
            assert "click_clear_all" in state["events"]
            assert "click_cancel" not in state["events"]
            assert "click_confirm" not in state["events"]
            legacy_results = json.loads(
                (work_dir / "browser/primary-finish-legacy-dialog/results.json").read_text(
                    encoding="utf-8"
                )
            )
            assert len(legacy_results) == 1 and legacy_results[0]["status"] == "failed"
            assert legacy_results[0]["error"] == "timeout"
    finally:
        site_srv.shutdown()
        api_srv.shutdown()
        site_srv.server_close()
        api_srv.server_close()


def test_http_route_coverage_tracks_admin_and_app_surfaces_and_enforces_temp_root(tmp_path):
    """验证路由覆盖率按 admin/app 双端统计真实路由、排除内部绑定探针并限制受控临时输出。"""
    from fastapi import FastAPI
    from httpx import ASGITransport, AsyncClient

    from fixtures.resource_ownership import ResourceOwnershipError
    from framework.starter_web.context.http_observation import HttpObservation

    HttpRouteCoverage.reset()
    app = FastAPI()

    @app.get("/admin-api/system/user/page")
    async def system_user_page():
        return {"code": 0, "data": []}

    @app.get("/admin-api/member/user/page")
    async def admin_member_page():
        return {"code": 0, "data": []}

    @app.get("/admin-api/member/user/{user_id}")
    async def admin_member_detail(user_id: int):
        return {"code": 0, "data": {"id": user_id}}

    @app.post("/app-api/member/auth/login")
    async def app_member_login():
        return {"code": 0, "data": {"accessToken": "tok"}}

    @app.get("/admin-api/__test_binding")
    async def test_binding_probe():
        return {"ok": True}

    @app.get("/health")
    async def health_probe():
        return {"ok": True}

    class _ObserveMiddleware:
        def __init__(self, inner):
            self.inner = inner

        async def __call__(self, scope, receive, send):
            if scope["type"] == "http":
                scope.setdefault("state", {})[HttpObservation.KEY] = HttpObservation(
                    status=200, business_code=0
                )
            await self.inner(scope, receive, send)

    app.add_middleware(_ObserveMiddleware)
    app.add_middleware(HttpRouteCoverage)
    HttpRouteCoverage.register(app)

    snapshot_before = HttpRouteCoverage.snapshot()
    assert snapshot_before["summary"]["admin"] == {"total": 3, "covered": 0}
    assert snapshot_before["summary"]["app"] == {"total": 1, "covered": 0}
    assert snapshot_before["summary"]["overall"] == {"total": 4, "covered": 0}
    registered_paths = {item["path"] for item in snapshot_before["routes"]}
    assert "/admin-api/member/user/page" in registered_paths
    assert "/app-api/member/auth/login" in registered_paths
    assert "/admin-api/__test_binding" not in registered_paths
    assert "/health" not in registered_paths

    async def exercise():
        async with asyncio.timeout(15):
            async with AsyncClient(
                transport=ASGITransport(app=app), base_url="http://testserver"
            ) as client:
                assert (await client.get("/admin-api/member/user/page")).status_code == 200
                assert (await client.post("/app-api/member/auth/login")).status_code == 200

    asyncio.run(exercise())
    snapshot_after = HttpRouteCoverage.snapshot()
    assert snapshot_after["summary"]["admin"] == {"total": 3, "covered": 1}
    assert snapshot_after["summary"]["app"] == {"total": 1, "covered": 1}
    assert snapshot_after["summary"]["overall"] == {"total": 4, "covered": 2}
    by_path = {item["path"]: item for item in snapshot_after["routes"]}
    # 静态路径 /admin-api/member/user/page 优先于参数化路径 /admin-api/member/user/{user_id}。
    assert len(by_path["/admin-api/member/user/page"]["outcomes"]) == 1
    assert len(by_path["/admin-api/member/user/{user_id}"]["outcomes"]) == 0

    with pytest.raises(ResourceOwnershipError):
        HttpRouteCoverage.save(tmp_path / "outside-coverage.json", repo_root=tmp_path)

    temp_root = tmp_path / "Temp"
    temp_root.mkdir()
    saved = HttpRouteCoverage.save(temp_root / "run-01/route-coverage.json", repo_root=tmp_path)
    saved_doc = json.loads(saved.read_text(encoding="utf-8"))
    assert saved_doc["schemaVersion"] == 2
    assert saved_doc["summary"]["admin"]["total"] == 3
    assert saved_doc["summary"]["app"]["total"] == 1
    HttpRouteCoverage.reset()


def test_vite_proxy_env_consistency_and_host_helpers(tmp_path):
    """核验管理端 vite.config.ts 代理变量名、子路径配置及走查宿主辅助函数契约。"""
    repo_root = Path(__file__).resolve().parents[2]
    vite_config = (repo_root / "dushan-frontend/apps/web-ele/vite.config.ts").read_text(
        encoding="utf-8"
    )
    assert "VITE_API_PROXY_TARGET" in vite_config
    assert "VITE_PROXY_TARGET" not in vite_config

    vite_env_loader = (
        repo_root / "dushan-frontend/internal/vite-config/src/utils/env.ts"
    ).read_text(encoding="utf-8")
    assert "VITE_BASE" in vite_env_loader
    router_index = (repo_root / "dushan-frontend/apps/web-ele/src/router/index.ts").read_text(
        encoding="utf-8"
    )
    assert "import.meta.env.BASE_URL" in router_index

    tools_dir = repo_root / "dushan-test/tools"
    for script in tools_dir.rglob("*.mjs"):
        text = script.read_text(encoding="utf-8")
        assert "VITE_PROXY_TARGET" not in text, f"脚本错误引用了无效代理变量名：{script}"
        assert "VITE_BASE" not in text, f"脚本错误引用了无效环境变量 VITE_BASE：{script}"
        assert 'button[data-slot="dialog-close"]' not in text, f"脚本残留失效关闭选择器：{script}"
        assert "/dashboard/analytics" not in text, f"脚本残留已删除旧路由：{script}"

    assert not (tools_dir / "frontend-audit/session_ttl.py").exists()

    assert resolve_audit_base_path(None) == "/"
    assert resolve_audit_base_path("/console") == "/console/"
    assert resolve_audit_base_path("/console/") == "/console/"
    for bad_base in ("", "   ", "console", "/console?a=1", "/console#h", "/a/../b"):
        with pytest.raises(ValueError):
            resolve_audit_base_path(bad_base)

    bin_dir = tmp_path / "mysql-bin"
    bin_dir.mkdir()
    with pytest.raises(FileNotFoundError, match="mysqldump"):
        resolve_mysqldump_executable(str(bin_dir))
    fake_name = "mysqldump.exe" if os.name == "nt" else "mysqldump"
    fake_exe = bin_dir / fake_name
    fake_exe.write_text("", encoding="utf-8")
    if os.name != "nt":
        fake_exe.chmod(0o755)
    resolved_dump = resolve_mysqldump_executable(str(bin_dir))
    assert Path(resolved_dump).name.lower().startswith("mysqldump")


def test_audit_runner_qr_and_codegen_strict_guards(tmp_path):
    """验证走查执行器、扫码脚本与代码生成脚本在启动前拒绝非法参数、越界目录与缺解释器。"""
    import http.server
    import threading

    repo_root = Path(__file__).resolve().parents[2]
    run_mjs = repo_root / "dushan-test/tools/frontend-audit/run.mjs"
    qr_mjs = repo_root / "dushan-test/tools/qr-login-browser.mjs"
    codegen_mjs = repo_root / "dushan-test/tools/codegen-browser.mjs"
    node_exe = shutil.which("node")
    assert node_exe is not None, "测试需要 node 可执行文件"

    temp_root = tmp_path / "Temp"
    res_root = temp_root / "test-resources"
    work_dir = temp_root / "audit-guards"
    qr_work_dir = temp_root / "qr-guards"
    codegen_work_dir = temp_root / "codegen-guards"
    for folder in (res_root, work_dir, qr_work_dir, codegen_work_dir):
        folder.mkdir(parents=True)

    run_id = "run_guard_01"
    audit_run_id = "audit_guard_01"
    instance_token = "inst_guard_01"
    redis_run_id = "redis_guard_01"
    build_id = "build_guard_01"
    manifest_path = res_root / "resources.json"
    manifest_path.write_text(
        json.dumps(
            {
                "schema_version": 2,
                "run_id": run_id,
                "resource_root": str(res_root),
                "mysql_port": 39891,
                "redis_port": 39892,
                "redis_run_id": redis_run_id,
                "allowed_redis_dbs": [0],
            }
        ),
        encoding="utf-8",
    )

    binding_holder: dict[str, dict] = {"direct": {}, "site": {}}

    class BindingHandler(http.server.BaseHTTPRequestHandler):
        def log_message(self, fmt, *args):
            pass

        def do_GET(self):
            if self.path == "/admin-api/__test_binding":
                payload = json.dumps(binding_holder["direct"]).encode("utf-8")
                self.send_response(200)
                self.send_header("Content-Type", "application/json; charset=utf-8")
                self.send_header("Content-Length", str(len(payload)))
                self.end_headers()
                self.wfile.write(payload)
                return
            self.send_response(404)
            self.end_headers()

    srv = http.server.ThreadingHTTPServer(("127.0.0.1", 0), BindingHandler)
    thread = threading.Thread(target=srv.serve_forever, daemon=True)
    thread.start()
    port = srv.server_address[1]
    try:
        origin = f"http://localhost:{port}"
        valid_binding = {
            "auditRunId": audit_run_id,
            "instanceToken": instance_token,
            "buildId": build_id,
            "basePath": "/",
            "resourceRunId": run_id,
            "resourceRoot": str(res_root),
            "origin": origin,
            "apiPort": port,
            "webPort": port,
            "database": "guard_stub_db",
            "mysqlPort": 39891,
            "redisPort": 39892,
            "redisRunId": redis_run_id,
            "redisDb": 0,
            "lockHeld": True,
        }
        binding_holder["direct"] = dict(valid_binding)
        server_doc = {
            **valid_binding,
            "resourceManifest": str(manifest_path),
            "workDir": str(work_dir),
            "adminPassword": "GuardPassword!1",
        }
        (work_dir / "server.json").write_text(json.dumps(server_doc), encoding="utf-8")
        (qr_work_dir / "server.json").write_text(
            json.dumps(
                {
                    "runId": "qr_guard_run_01",
                    "binding": valid_binding,
                    "historyMode": "history",
                    "apiPort": port,
                    "webPort": port,
                    "basePath": "/",
                    "adminPassword": "GuardPassword!1",
                }
            ),
            encoding="utf-8",
        )

        base_env = dict(
            os.environ,
            DUSHAN_AUDIT_WORKDIR=str(work_dir),
            TEMP=str(tmp_path),
            TMP=str(tmp_path),
            TMPDIR=str(tmp_path),
        )
        for key in (
            "DUSHAN_AUDIT_SERVER",
            "DUSHAN_AUDIT_BROWSER",
            "DUSHAN_AUDIT_PROFILE",
            "DUSHAN_AUDIT_CASE_FILTER",
            "DUSHAN_AUDIT_BASE_PATH",
            "DUSHAN_QR_HISTORY",
            "DUSHAN_QR_PYTHON",
            "DUSHAN_QR_WORKDIR",
            "DUSHAN_QR_BASE_PATH",
            "DUSHAN_CODEGEN_ORIGIN",
            "DUSHAN_CODEGEN_ENTRY_PATH",
        ):
            base_env.pop(key, None)

        # run.mjs 非法阶段名、空证据目录、路径穿越证据目录、空过滤器、无效正则、空浏览器名、空站点描述。
        invalid_invocations = [
            (["run"], base_env, "不允许"),
            (["../evil"], base_env, "阶段名称非法"),
            (["no-such-phase"], base_env, "未知走查阶段"),
            (["primary-finish", ""], base_env, "证据目录名非法"),
            (["primary-finish", "a/b"], base_env, "证据目录名非法"),
            (["primary-finish"], {**base_env, "DUSHAN_AUDIT_BROWSER": ""}, "DUSHAN_AUDIT_BROWSER"),
            (
                ["primary-finish"],
                {**base_env, "DUSHAN_AUDIT_CASE_FILTER": ""},
                "DUSHAN_AUDIT_CASE_FILTER",
            ),
            (
                ["primary-finish"],
                {**base_env, "DUSHAN_AUDIT_CASE_FILTER": "[unclosed"},
                "正则表达式",
            ),
            (["primary-finish"], {**base_env, "DUSHAN_AUDIT_SERVER": ""}, "DUSHAN_AUDIT_SERVER"),
        ]
        for args, env_map, expected_msg in invalid_invocations:
            proc = subprocess.run(
                [node_exe, str(run_mjs), *args],
                cwd=tmp_path,
                env=env_map,
                capture_output=True,
                text=True,
                encoding="utf-8",
                timeout=20,
            )
            assert proc.returncode != 0, f"应失败：{args}"
            assert expected_msg in proc.stderr, (
                f"期望 {expected_msg!r}，实际 stderr={proc.stderr!r}"
            )

        # buildId 缺失或与实时探针不匹配在启动浏览器前即拒绝（不保留兼容分支）。
        (work_dir / "server.json").write_text(
            json.dumps({k: v for k, v in server_doc.items() if k != "buildId"}),
            encoding="utf-8",
        )
        missing_build = subprocess.run(
            [node_exe, str(run_mjs), "primary-finish"],
            cwd=tmp_path,
            env=base_env,
            capture_output=True,
            text=True,
            encoding="utf-8",
            timeout=20,
        )
        assert missing_build.returncode != 0
        assert "buildId" in missing_build.stderr
        (work_dir / "server.json").write_text(json.dumps(server_doc), encoding="utf-8")

        binding_holder["direct"] = {**valid_binding, "buildId": "different_build"}
        mismatch_build = subprocess.run(
            [node_exe, str(run_mjs), "primary-finish"],
            cwd=tmp_path,
            env=base_env,
            capture_output=True,
            text=True,
            encoding="utf-8",
            timeout=20,
        )
        assert mismatch_build.returncode != 0
        assert "buildId" in mismatch_build.stderr
        binding_holder["direct"] = dict(valid_binding)

        # basePath 按契约必填：server.json 或实时绑定探针缺 basePath 均直接拒绝，不做 '/' 回退。
        (work_dir / "server.json").write_text(
            json.dumps({k: v for k, v in server_doc.items() if k != "basePath"}),
            encoding="utf-8",
        )
        missing_server_base = subprocess.run(
            [node_exe, str(run_mjs), "primary-finish"],
            cwd=tmp_path,
            env=base_env,
            capture_output=True,
            text=True,
            encoding="utf-8",
            timeout=20,
        )
        assert missing_server_base.returncode != 0
        assert "basePath" in missing_server_base.stderr
        (work_dir / "server.json").write_text(json.dumps(server_doc), encoding="utf-8")

        binding_holder["direct"] = {k: v for k, v in valid_binding.items() if k != "basePath"}
        missing_live_base = subprocess.run(
            [node_exe, str(run_mjs), "primary-finish"],
            cwd=tmp_path,
            env=base_env,
            capture_output=True,
            text=True,
            encoding="utf-8",
            timeout=20,
        )
        assert missing_live_base.returncode != 0
        assert "basePath" in missing_live_base.stderr
        binding_holder["direct"] = dict(valid_binding)

        # 扫码脚本：非法 DUSHAN_QR_HISTORY、缺 runId、缺 basePath、残留 result.json、缺/不存在 Python 解释器均拒绝。
        qr_env = {**base_env, "DUSHAN_QR_WORKDIR": str(qr_work_dir)}
        (qr_work_dir / "server.json").write_text(
            json.dumps(
                {
                    "apiPort": port,
                    "webPort": port,
                    "basePath": "/",
                    "adminPassword": "GuardPassword!1",
                }
            ),
            encoding="utf-8",
        )
        missing_qr_run_id = subprocess.run(
            [node_exe, str(qr_mjs)],
            cwd=tmp_path,
            env=qr_env,
            capture_output=True,
            text=True,
            encoding="utf-8",
            timeout=20,
        )
        assert missing_qr_run_id.returncode != 0
        assert "runId" in missing_qr_run_id.stderr

        (qr_work_dir / "server.json").write_text(
            json.dumps(
                {
                    "runId": "qr_guard_run_01",
                    "binding": valid_binding,
                    "historyMode": "history",
                    "apiPort": port,
                    "webPort": port,
                    "adminPassword": "GuardPassword!1",
                }
            ),
            encoding="utf-8",
        )
        missing_qr_base = subprocess.run(
            [node_exe, str(qr_mjs)],
            cwd=tmp_path,
            env=qr_env,
            capture_output=True,
            text=True,
            encoding="utf-8",
            timeout=20,
        )
        assert missing_qr_base.returncode != 0
        assert "basePath" in missing_qr_base.stderr
        (qr_work_dir / "server.json").write_text(
            json.dumps(
                {
                    "runId": "qr_guard_run_01",
                    "binding": valid_binding,
                    "historyMode": "history",
                    "apiPort": port,
                    "webPort": port,
                    "basePath": "/",
                    "adminPassword": "GuardPassword!1",
                }
            ),
            encoding="utf-8",
        )
        (qr_work_dir / "result.json").write_text(
            json.dumps({"runId": "old", "checked": []}), encoding="utf-8"
        )
        stale_qr_result = subprocess.run(
            [node_exe, str(qr_mjs)],
            cwd=tmp_path,
            env=qr_env,
            capture_output=True,
            text=True,
            encoding="utf-8",
            timeout=20,
        )
        assert stale_qr_result.returncode != 0
        assert "result.json" in stale_qr_result.stderr
        (qr_work_dir / "result.json").unlink()
        for bad_hist in ("", "unknown", "HASH"):
            bad_qr_hist = subprocess.run(
                [node_exe, str(qr_mjs)],
                cwd=tmp_path,
                env={**qr_env, "DUSHAN_QR_HISTORY": bad_hist},
                capture_output=True,
                text=True,
                encoding="utf-8",
                timeout=20,
            )
            assert bad_qr_hist.returncode != 0
            assert "DUSHAN_QR_HISTORY" in bad_qr_hist.stderr

        no_python_qr = subprocess.run(
            [node_exe, str(qr_mjs)],
            cwd=tmp_path,
            env=qr_env,
            capture_output=True,
            text=True,
            encoding="utf-8",
            timeout=20,
        )
        assert no_python_qr.returncode != 0
        assert "DUSHAN_QR_PYTHON" in no_python_qr.stderr

        bad_python_qr = subprocess.run(
            [node_exe, str(qr_mjs)],
            cwd=tmp_path,
            env={**qr_env, "DUSHAN_QR_PYTHON": str(tmp_path / "missing-python.exe")},
            capture_output=True,
            text=True,
            encoding="utf-8",
            timeout=20,
        )
        assert bad_python_qr.returncode != 0
        assert "Python 解释器不存在" in bad_python_qr.stderr

        # 代码生成脚本：拒绝 Temp 根目录本身、越界目录、以及残留 browser-done.json。
        for bad_dir, expected_err in (
            (str(temp_root), "不能等于受控根目录本身"),
            (str(tmp_path / "outside"), "越出允许目录"),
        ):
            bad_cg = subprocess.run(
                [node_exe, str(codegen_mjs)],
                cwd=tmp_path,
                env={**base_env, "DUSHAN_CODEGEN_WORKDIR": bad_dir},
                capture_output=True,
                text=True,
                encoding="utf-8",
                timeout=20,
            )
            assert bad_cg.returncode != 0
            assert expected_err in bad_cg.stderr

        (codegen_work_dir / "browser-done.json").write_text(
            json.dumps({"runId": "old", "success": True}), encoding="utf-8"
        )
        stale_cg = subprocess.run(
            [node_exe, str(codegen_mjs)],
            cwd=tmp_path,
            env={**base_env, "DUSHAN_CODEGEN_WORKDIR": str(codegen_work_dir)},
            capture_output=True,
            text=True,
            encoding="utf-8",
            timeout=20,
        )
        assert stale_cg.returncode != 0
        assert "browser-done.json" in stale_cg.stderr

        # 代码生成脚本：未设 DUSHAN_CODEGEN_ORIGIN 且 browser-server.json 缺 frontendOrigin 必须直接拒绝。
        (codegen_work_dir / "browser-done.json").unlink()
        (codegen_work_dir / "browser-server.json").write_text(
            json.dumps({"runId": "cg_guard_01", "port": port}),
            encoding="utf-8",
        )
        missing_cg_origin = subprocess.run(
            [node_exe, str(codegen_mjs)],
            cwd=tmp_path,
            env={**base_env, "DUSHAN_CODEGEN_WORKDIR": str(codegen_work_dir)},
            capture_output=True,
            text=True,
            encoding="utf-8",
            timeout=20,
        )
        assert missing_cg_origin.returncode != 0
        assert "frontendOrigin" in missing_cg_origin.stderr
    finally:
        srv.shutdown()
        srv.server_close()


def test_audit_runner_injected_failures_state_isolation_and_ttl_flow(
    tmp_path, audit_session_bundle
):
    """用本地替身站点与无头浏览器注入旧状态、零场景、准备错、空响应、身份变化、清理失败、令牌轮换与 TTL 恢复。"""
    import http.server
    import threading
    from urllib.parse import parse_qs, urlsplit

    repo_root = Path(__file__).resolve().parents[2]
    run_mjs = repo_root / "dushan-test/tools/frontend-audit/run.mjs"
    auth_roles_mjs = repo_root / "dushan-test/tools/frontend-audit/auth-roles.mjs"
    node_exe = shutil.which("node")
    assert node_exe is not None, "测试需要 node 可执行文件"

    playwright_entry, client_bundle = audit_session_bundle

    temp_root = tmp_path / "Temp"
    res_root = temp_root / "test-resources"
    work_dir = temp_root / "audit-injected"
    for folder in (res_root, work_dir):
        folder.mkdir(parents=True)

    run_id = "run_injected_01"
    audit_run_id = "audit_injected_01"
    instance_token = "inst_injected_01"
    redis_run_id = "redis_injected_01"
    build_id = "build_injected_01"
    admin_password = "InjectedAdmin!1"

    manifest_path = res_root / "resources.json"
    manifest_path.write_text(
        json.dumps(
            {
                "schema_version": 2,
                "run_id": run_id,
                "resource_root": str(res_root),
                "mysql_port": 39911,
                "redis_port": 39912,
                "redis_run_id": redis_run_id,
                "allowed_redis_dbs": [0],
            }
        ),
        encoding="utf-8",
    )

    state = {
        "startup_pageerror": False,
        "principal_username": "admin",
        "break_home_cleanup": False,
        "dialog_mode": "alertdialog",
        "empty_probe_response": False,
        "abort_probe_request": False,
        "refresh_probe": None,
        "probe_attempts": [],
        "oauth_ttl": 1800,
        "oauth_put_calls": 0,
        "delete_calls": 0,
        "role_mutation_calls": 0,
    }

    def render_html() -> str:
        startup_err = (
            "setTimeout(() => { throw new Error('injected_startup_pageerror'); }, 10);"
            if state["startup_pageerror"]
            else ""
        )
        break_cleanup = "true" if state["break_home_cleanup"] else "false"
        empty_probe = "true" if state["empty_probe_response"] else "false"
        abort_probe = "true" if state["abort_probe_request"] else "false"
        dialog_html = (
            """<div id="clear-dialog" role="alertdialog" aria-labelledby="clear-title" style="display:none">
              <h2 id="clear-title">清空当前 Redis 库</h2>
              <p>FLUSHDB</p>
              <input type="text" placeholder="请输入 CLEAR" />
              <button type="button" id="cancel-btn">取消</button>
            </div>"""
            if state["dialog_mode"] == "alertdialog"
            else """<div id="clear-dialog" class="el-message-box" style="display:none">
              <p>FLUSHDB</p><button type="button" id="cancel-btn">取消</button>
            </div>"""
        )
        return f"""<!doctype html>
<html>
  <head><meta charset="utf-8"><title>Injected Stub</title></head>
  <body>
    <div id="app"></div>
    <section id="login-view">
      <input type="text" placeholder="请输入用户名" />
      <input type="password" placeholder="密码" />
      <button type="button" id="login-btn">login</button>
    </section>
    <main id="__vben_main_content" style="display:none">
      <button type="button" id="clear-btn">清空当前库</button>
    </main>
    {dialog_html}
    <script>
      {startup_err}
      const route = {{ value: {{ path: '/' }} }};
      const saved = localStorage.getItem('stub_login');
      let currentLogin = saved === null ? null : AuditSession.decodeLoginResult(JSON.parse(saved), '登录');
      function syncRoute() {{
        const raw = window.location.hash.startsWith('#') ? window.location.hash.slice(1) : '/';
        route.value.path = raw || '/';
        const onAuth = route.value.path.startsWith('/auth/');
        const hideMain = onAuth || ({break_cleanup} && route.value.path === '/home');
        document.querySelector('#login-view').style.display = onAuth ? 'block' : 'none';
        document.querySelector('#__vben_main_content').style.display = hideMain ? 'none' : 'block';
        if (!onAuth && currentLogin !== null) {{
          fetch('/admin-api/system/auth/get-permission-info', {{
            headers: {{ Authorization: 'Bearer ' + currentLogin.accessToken }}
          }});
        }}
      }}
      window.addEventListener('hashchange', syncRoute);
      syncRoute();
      document.querySelector('#app').__vue_app__ = {{
        config: {{ globalProperties: {{ $router: {{ currentRoute: route }} }} }}
      }};
      document.querySelector('#login-btn').addEventListener('click', async () => {{
        const username = document.querySelector('input[placeholder="请输入用户名"]').value;
        const password = document.querySelector('input[placeholder="密码"]').value;
        const res = await fetch('/admin-api/system/auth/login', {{
          method: 'POST',
          headers: {{ 'Content-Type': 'application/json' }},
          body: JSON.stringify({{ username, password }}),
        }});
        const data = await res.json();
        if (data.code === 0) {{
          currentLogin = AuditSession.decodeLoginResult(data.data, '登录');
          localStorage.setItem('stub_login', JSON.stringify(currentLogin));
        }}
        window.location.hash = '#/home';
        syncRoute();
      }});
      document.querySelector('#clear-btn').addEventListener('click', async () => {{
        if ({empty_probe}) {{
          await fetch('/admin-api/infra/cache/monitor/empty-probe', {{
            headers: {{ Authorization: 'Bearer ' + currentLogin.accessToken }}
          }});
        }}
        if ({abort_probe}) {{
          fetch('/admin-api/infra/cache/monitor/drop-probe', {{
            headers: {{ Authorization: 'Bearer ' + currentLogin.accessToken }}
          }}).catch(() => {{}});
        }}
        const mode = {json.dumps(state["refresh_probe"])};
        if (mode === 'retry') {{
          await AuditSession.createClient(currentLogin).get('/infra/cache/monitor/expired-probe');
        }} else if (mode === 'unlinked') {{
          const probe = () => fetch('/admin-api/infra/cache/monitor/expired-probe', {{
            headers: {{ Authorization: 'Bearer ' + currentLogin.accessToken }}
          }});
          await probe();
          const refreshed = await fetch('/admin-api/system/auth/refresh-token', {{
            method: 'POST',
            headers: {{ Authorization: 'Bearer ' + currentLogin.accessToken }}
          }});
          const refreshedBody = await refreshed.json();
          const refreshedLogin = AuditSession.decodeLoginResult(refreshedBody.data, '刷新');
          if (refreshedLogin.userId !== currentLogin.userId) throw new Error('续期身份不一致');
          currentLogin = refreshedLogin;
          localStorage.setItem('stub_login', JSON.stringify(currentLogin));
          await probe();
        }}
        document.querySelector('#clear-dialog').style.display = 'block';
      }});
      document.querySelector('#cancel-btn').addEventListener('click', () => {{
        document.querySelector('#clear-dialog').style.display = 'none';
      }});
    </script>
  </body>
</html>"""

    binding_doc: dict[str, object] = {}

    class StubHandler(http.server.BaseHTTPRequestHandler):
        def log_message(self, fmt, *args):
            pass

        def _send_json(self, payload, status=200):
            raw = json.dumps(payload).encode("utf-8")
            self.send_response(status)
            self.send_header("Content-Type", "application/json; charset=utf-8")
            self.send_header("Content-Length", str(len(raw)))
            self.end_headers()
            self.wfile.write(raw)

        def do_GET(self):
            if self.path == "/openapi.json":
                self._send_json(
                    {
                        "paths": {
                            "/admin-api/system/oauth2/client/update": {
                                "put": {
                                    "x-route-access": {"mode": "protected"},
                                    "requestBody": {
                                        "content": {
                                            "application/json": {
                                                "schema": {
                                                    "$ref": "#/components/schemas/OAuthClientUpdate"
                                                }
                                            }
                                        }
                                    },
                                }
                            },
                            "/admin-api/system/undeclared-probe": {
                                "get": {"summary": "missing route access"}
                            },
                        },
                        "components": {
                            "schemas": {
                                "OAuthClientUpdate": {
                                    "properties": {
                                        "id": {},
                                        "clientId": {},
                                        "name": {},
                                        "logo": {},
                                        "accessTokenValiditySeconds": {},
                                        "userType": {},
                                        "scopes": {},
                                        "autoApproveScopes": {},
                                        "authorities": {},
                                        "resourceIds": {},
                                        "credentialRevision": {},
                                    }
                                }
                            }
                        },
                    }
                )
                return
            parsed = urlsplit(self.path)
            auth_header = self.headers.get("Authorization")
            if parsed.path == "/admin-api/__test_binding":
                self._send_json(binding_doc)
                return
            if parsed.path == "/admin-api/system/auth/get-permission-info":
                self._send_json(
                    {
                        "code": 0,
                        "data": {
                            "user": {"id": "71", "username": state["principal_username"]},
                            "menus": [],
                        },
                    }
                )
                return
            if parsed.path == "/admin-api/infra/cache/monitor/empty-probe":
                self.send_response(200)
                self.send_header("Content-Type", "application/json; charset=utf-8")
                self.send_header("Content-Length", "0")
                self.end_headers()
                return
            if parsed.path == "/admin-api/infra/cache/monitor/drop-probe":
                self.connection.close()
                return
            if parsed.path == "/admin-api/infra/cache/monitor/expired-probe":
                rotated = auth_header == "Bearer rotated-access-token"
                state["probe_attempts"].append(
                    (
                        rotated,
                        "Idempotency-Key" in self.headers,
                        "X-Audit-Operation" in self.headers,
                    )
                )
                if rotated:
                    self._send_json({"code": 0, "data": True, "message": "", "error": None})
                elif auth_header == "Bearer initial-access-token":
                    self._send_json(
                        {"code": 1_004_003, "message": "expired", "data": None, "error": None}
                    )
                else:
                    self._send_json({"code": 1_004_001})
                return
            if parsed.path == "/admin-api/system/oauth2/client/page":
                self._send_json(
                    {
                        "code": 0,
                        "data": {
                            "items": [
                                {
                                    "id": "10100000080001",
                                    "clientId": "default",
                                    "name": "默认客户端",
                                    "logo": "https://localhost/favicon.ico",
                                    "accessTokenValiditySeconds": state["oauth_ttl"],
                                }
                            ]
                        },
                    }
                )
                return
            if parsed.path == "/admin-api/system/oauth2/client/get":
                query = parse_qs(parsed.query)
                self._send_json(
                    {
                        "code": 0,
                        "data": {
                            "id": query["id"][0],
                            "clientId": "default",
                            "name": "默认客户端",
                            "logo": "https://localhost/favicon.ico",
                            "userType": 2,
                            "scopes": ["user.read"],
                            "autoApproveScopes": [],
                            "authorities": [],
                            "resourceIds": [],
                            "status": 1,
                            "redirectUris": ["https://example.invalid"],
                            "authorizedGrantTypes": ["password"],
                            "refreshTokenValiditySeconds": 3600,
                            "credentialRevision": state["oauth_put_calls"] + 1,
                            "accessTokenValiditySeconds": state["oauth_ttl"],
                        },
                    }
                )
                return
            if parsed.path == "/admin-api/system/undeclared-probe":
                self._send_json({"code": 1_004_001 if auth_header is None else 0})
                return
            html = _session_page(render_html(), client_bundle)
            self.send_response(200)
            self.send_header("Content-Type", "text/html; charset=utf-8")
            self.send_header("Content-Length", str(len(html)))
            self.end_headers()
            self.wfile.write(html)

        def do_POST(self):
            parsed = urlsplit(self.path)
            length = int(self.headers.get("Content-Length", "0"))
            raw = self.rfile.read(length) if length > 0 else b""
            if parsed.path == "/admin-api/system/auth/login":
                body = json.loads(raw.decode("utf-8")) if raw else {}
                if body.get("password") == admin_password:
                    self._send_json(
                        {"code": 0, "data": {"accessToken": "initial-access-token", "userId": "71"}}
                    )
                else:
                    self._send_json({"code": 401, "message": "bad password"})
                return
            if parsed.path == "/admin-api/system/auth/refresh-token":
                self._send_json(
                    {
                        "code": 0,
                        "data": {"accessToken": "rotated-access-token", "userId": "71"},
                        "message": "",
                        "error": None,
                    }
                )
                return
            if parsed.path.startswith("/admin-api/system/permission/"):
                state["role_mutation_calls"] += 1
            self._send_json({"code": 0, "data": True})

        def do_PUT(self):
            parsed = urlsplit(self.path)
            length = int(self.headers.get("Content-Length", "0"))
            raw = self.rfile.read(length) if length > 0 else b""
            if parsed.path == "/admin-api/system/oauth2/client/update":
                if "Authorization" not in self.headers:
                    self._send_json({"code": 1_004_001})
                    return
                body = json.loads(raw.decode("utf-8"))
                if body["credentialRevision"] != state["oauth_put_calls"] + 1:
                    self._send_json({"code": 409}, status=409)
                    return
                state["oauth_put_calls"] += 1
                state["oauth_ttl"] = body["accessTokenValiditySeconds"]
                self._send_json({"code": 0, "data": True})
                return
            self._send_json({"code": 0, "data": True})

        def do_DELETE(self):
            state["delete_calls"] += 1
            self._send_json({"code": 0, "data": True})

    srv = http.server.ThreadingHTTPServer(("127.0.0.1", 0), StubHandler)
    thread = threading.Thread(target=srv.serve_forever, daemon=True)
    thread.start()
    port = srv.server_address[1]
    try:
        origin = f"http://localhost:{port}"
        binding_doc.update(
            {
                "auditRunId": audit_run_id,
                "instanceToken": instance_token,
                "buildId": build_id,
                "basePath": "/",
                "resourceRunId": run_id,
                "resourceRoot": str(res_root),
                "origin": origin,
                "apiPort": port,
                "webPort": port,
                "database": "injected_stub_db",
                "mysqlPort": 39911,
                "redisPort": 39912,
                "redisRunId": redis_run_id,
                "redisDb": 0,
                "lockHeld": True,
            }
        )
        server_doc = {
            **binding_doc,
            "resourceManifest": str(manifest_path),
            "workDir": str(work_dir),
            "adminPassword": admin_password,
        }
        (work_dir / "server.json").write_text(json.dumps(server_doc), encoding="utf-8")

        base_env = dict(
            os.environ,
            DUSHAN_AUDIT_WORKDIR=str(work_dir),
            PLAYWRIGHT_ENTRY=playwright_entry,
            TEMP=str(tmp_path),
            TMP=str(tmp_path),
            TMPDIR=str(tmp_path),
        )
        for key in (
            "DUSHAN_AUDIT_SERVER",
            "DUSHAN_AUDIT_BROWSER",
            "DUSHAN_AUDIT_PROFILE",
            "DUSHAN_AUDIT_CASE_FILTER",
        ):
            base_env.pop(key, None)

        def run_phase(phase_name: str, evidence: str, extra_env: dict[str, str] | None = None):
            env = {**base_env, **(extra_env or {})}
            return subprocess.run(
                [node_exe, str(run_mjs), phase_name, evidence],
                cwd=tmp_path,
                env=env,
                capture_output=True,
                text=True,
                encoding="utf-8",
                timeout=60,
            )

        # 1. 零场景执行必须失败。
        zero_run = run_phase(
            "primary-finish",
            "zero-cases",
            {"DUSHAN_AUDIT_CASE_FILTER": "^__no_matching_case__$"},
        )
        assert zero_run.returncode != 0
        zero_summary = json.loads(
            (work_dir / "browser/zero-cases/phase-summary.json").read_text(encoding="utf-8")
        )
        assert zero_summary["status"] == "failed"
        assert zero_summary["passed"] == 0
        assert any(item["kind"] == "zero-cases" for item in zero_summary["phaseFailures"])

        # 2. 准备阶段未归属 pageerror 必须导致阶段失败。
        state["startup_pageerror"] = True
        startup_err_run = run_phase(
            "primary-finish",
            "startup-pageerror",
            {"DUSHAN_AUDIT_CASE_FILTER": "缓存管理"},
        )
        state["startup_pageerror"] = False
        assert startup_err_run.returncode != 0
        startup_summary = json.loads(
            (work_dir / "browser/startup-pageerror/phase-summary.json").read_text(encoding="utf-8")
        )
        assert any(
            item["kind"] == "unattributed-pageerror" for item in startup_summary["phaseFailures"]
        )

        # 3. 空响应体必须被判定协议错误并失败。
        state["empty_probe_response"] = True
        empty_run = run_phase(
            "primary-finish",
            "empty-response",
            {"DUSHAN_AUDIT_CASE_FILTER": "缓存管理"},
        )
        state["empty_probe_response"] = False
        assert empty_run.returncode != 0
        empty_results = json.loads(
            (work_dir / "browser/empty-response/results.json").read_text(encoding="utf-8")
        )
        assert empty_results[0]["status"] == "failed"
        assert any(r["reason"] == "empty-response" for r in empty_results[0]["requests"])

        # 4. 业务请求中断（requestfailed）必须导致失败。
        state["abort_probe_request"] = True
        abort_run = run_phase(
            "primary-finish",
            "request-failed",
            {"DUSHAN_AUDIT_CASE_FILTER": "缓存管理"},
        )
        state["abort_probe_request"] = False
        assert abort_run.returncode != 0
        failed_reqs = json.loads(
            (work_dir / "browser/request-failed/failed-requests.json").read_text(encoding="utf-8")
        )
        assert len(failed_reqs) >= 1

        # 5. 身份变化必须导致失败。
        state["principal_username"] = "switched-user"
        identity_run = run_phase(
            "primary-finish",
            "identity-drift",
            {"DUSHAN_AUDIT_CASE_FILTER": "缓存管理"},
        )
        state["principal_username"] = "admin"
        assert identity_run.returncode != 0
        assert "switched-user" not in identity_run.stderr + identity_run.stdout
        assert "principal-mismatch" in identity_run.stderr

        # 6. 清理失败必须保留首因并额外记录 cleanupError。
        state["dialog_mode"] = "el_message_box"
        state["break_home_cleanup"] = True
        cleanup_run = run_phase(
            "primary-finish",
            "cleanup-preserves-primary",
            {"DUSHAN_AUDIT_CASE_FILTER": "缓存管理"},
        )
        state["dialog_mode"] = "alertdialog"
        state["break_home_cleanup"] = False
        assert cleanup_run.returncode != 0
        cleanup_results = json.loads(
            (work_dir / "browser/cleanup-preserves-primary/results.json").read_text(
                encoding="utf-8"
            )
        )
        assert cleanup_results[0]["status"] == "failed"
        assert cleanup_results[0]["error"] == "timeout"
        assert "cleanupError" in cleanup_results[0]

        # 7. 同页同内容且令牌已轮换，只有共用操作标识的重放才能消除过期失败。
        for phase, mode, expected_exit, expected_reason in (
            ("unlinked-rotation", "unlinked", 1, "business-error"),
            ("token-rotation", "retry", 0, "recovered"),
        ):
            state["refresh_probe"] = mode
            state["probe_attempts"].clear()
            refresh_run = run_phase(
                "primary-finish",
                phase,
                {"DUSHAN_AUDIT_CASE_FILTER": "缓存管理"},
            )
            assert refresh_run.returncode == expected_exit, refresh_run.stdout + refresh_run.stderr
            evidence_dir = work_dir / "browser" / phase
            summary = json.loads((evidence_dir / "phase-summary.json").read_text(encoding="utf-8"))
            (result,) = json.loads((evidence_dir / "results.json").read_text(encoding="utf-8"))
            expected_status = "passed" if expected_exit == 0 else "failed"
            assert summary["status"] == result["status"] == expected_status
            assert summary["tokenRotations"] == 2
            assert summary["phaseFailures"] == []
            assert state["probe_attempts"] == [(False, False, False), (True, False, False)]
            assert [
                (call["method"], call["http"], call["code"], call["reason"])
                for call in result["requests"][-3:]
            ] == [
                ("GET", 200, 1_004_003, expected_reason),
                ("POST", 200, 0, "ok"),
                ("GET", 200, 0, "ok"),
            ]
        state["refresh_probe"] = None

        # 8. 旧状态文件冲突（admin-crud）与删除矩阵前置缺失（零删除调用）。
        (work_dir / "admin-state.json").write_text(
            json.dumps({"_meta": {"auditRunId": "old_run"}, "menu": {"id": "1"}}),
            encoding="utf-8",
        )
        stale_admin = run_phase("admin-crud", "stale-admin")
        assert stale_admin.returncode != 0
        assert "state-conflict" in stale_admin.stderr
        (work_dir / "admin-state.json").unlink()

        valid_meta = {
            "auditRunId": audit_run_id,
            "instanceToken": instance_token,
            "buildId": build_id,
            "origin": origin,
            "basePath": "/",
            "database": "injected_stub_db",
        }
        (work_dir / "core-state.json").write_text(
            json.dumps(
                {"_meta": valid_meta, "role": {"id": "1"}, "post": {"id": "2"}, "dept": {"id": "3"}}
            ),
            encoding="utf-8",
        )
        (work_dir / "accounts-state.json").write_text(
            json.dumps(
                {
                    "_meta": valid_meta,
                    "user": {"id": "4"},
                    "mailAccount": {"id": "5"},
                    "smsChannel": {"id": "6"},
                }
            ),
            encoding="utf-8",
        )
        (work_dir / "content-state.json").write_text(
            json.dumps(
                {
                    "_meta": valid_meta,
                    "dictType": {"id": "7", "record": {"name": "d"}},
                    "dictData": {"id": "8"},
                    "configType": {"id": "9", "record": {"name": "c"}},
                    "configData": {"id": "10"},
                    "notice": {"id": "11"},
                    "announcement": {"id": "12"},
                    "mailTemplate": {"id": "13"},
                }
            ),
            encoding="utf-8",
        )
        # 故意缺少 admin.socialClient。
        (work_dir / "admin-state.json").write_text(
            json.dumps({"_meta": valid_meta, "menu": {"id": "14"}}),
            encoding="utf-8",
        )
        (work_dir / "infra-state.json").write_text(
            json.dumps(
                {"_meta": valid_meta, "fileConfig": {"id": "15"}, "dataSource": {"id": "16"}}
            ),
            encoding="utf-8",
        )
        state["delete_calls"] = 0
        missing_del = run_phase("delete-matrix", "missing-delete-prereq")
        assert missing_del.returncode != 0
        assert "missing-prerequisites" in missing_del.stderr
        assert state["delete_calls"] == 0

        # 9. auth-roles 筛选早于准备：零匹配时不执行任何角色/菜单写请求，并由零场景门禁判失败。
        state["role_mutation_calls"] = 0
        filtered_roles = run_phase(
            "auth-roles",
            "filtered-auth-roles",
            {"DUSHAN_AUDIT_CASE_FILTER": "^__no_match__$"},
        )
        assert filtered_roles.returncode != 0
        assert state["role_mutation_calls"] == 0

        # 版本冲突时 restoreRoleMenusSafely 拒绝覆盖旧集合。
        revision_check = subprocess.run(
            [
                node_exe,
                "--input-type=module",
                "-e",
                (
                    f"import assert from 'node:assert/strict'; "
                    f"import {{ restoreRoleMenusSafely }} from {json.dumps(auth_roles_mjs.as_uri())}; "
                    "let writes = 0; "
                    "const fakeApi = { assert, async request(path, opts) { "
                    "  if (opts?.method === 'POST') { writes += 1; return { body: { code: 0, data: true } }; } "
                    "  return { body: { code: 0, data: { roleId: '10', menuIds: ['1'], authorizationRevision: 9 } } }; "
                    "} }; "
                    "await assert.rejects(() => restoreRoleMenusSafely(fakeApi, '10', "
                    "{ expectedRevision: 8, expectedMenuIds: ['1'], targetMenuIds: [] }), /权限版本已发生变化/); "
                    "assert.equal(writes, 0);"
                ),
            ],
            cwd=tmp_path,
            capture_output=True,
            text=True,
            encoding="utf-8",
            timeout=20,
        )
        assert revision_check.returncode == 0, revision_check.stderr

        # 10. session-ttl 与 session-restore：单路径设置、禁止覆盖待恢复记录、防跨轮恢复与读回核实。
        state["oauth_ttl"] = 1800
        state["oauth_put_calls"] = 0
        ttl_set = run_phase("session-ttl", "ttl-set")
        assert ttl_set.returncode == 0, ttl_set.stdout + ttl_set.stderr
        assert state["oauth_ttl"] == 20
        assert state["oauth_put_calls"] == 1
        assert (work_dir / "oauth-default-restore.json").is_file()

        puts_before = state["oauth_put_calls"]
        ttl_dup = run_phase("session-ttl", "ttl-dup")
        assert ttl_dup.returncode != 0
        assert state["oauth_put_calls"] == puts_before

        restore_file = work_dir / "oauth-default-restore.json"
        original_restore_text = restore_file.read_text(encoding="utf-8")
        tampered = json.loads(original_restore_text)
        assert tampered["revision"] == 1
        assert tampered["confirmed"]["revision"] == 2
        tampered["_meta"]["auditRunId"] = "foreign_run_id"
        restore_file.write_text(json.dumps(tampered), encoding="utf-8")
        bad_restore = run_phase("session-restore", "ttl-bad-restore")
        assert bad_restore.returncode != 0
        assert state["oauth_ttl"] == 20
        assert state["oauth_put_calls"] == puts_before

        restore_file.write_text(original_restore_text, encoding="utf-8")
        good_restore = run_phase("session-restore", "ttl-good-restore")
        assert good_restore.returncode == 0, good_restore.stdout + good_restore.stderr
        assert state["oauth_ttl"] == 1800
        assert state["oauth_put_calls"] == 2
        assert not restore_file.exists()

        # 11. auth-matrix 缺 x-route-access 单列契约失败且仍测匿名拒绝。
        matrix_run = run_phase("auth-matrix", "missing-access-decl")
        assert matrix_run.returncode != 0
        matrix_dir = work_dir / "browser/missing-access-decl"
        matrix_results = json.loads((matrix_dir / "results.json").read_text(encoding="utf-8"))
        assert sorted((item["name"], item["status"]) for item in matrix_results) == [
            ("OpenAPI 路由访问声明完整性", "failed"),
            ("匿名鉴权 GET /admin-api/system/undeclared-probe", "passed"),
            ("匿名鉴权 PUT /admin-api/system/oauth2/client/update", "passed"),
        ]
        missing = json.loads((matrix_dir / "missing-route-access.json").read_text(encoding="utf-8"))
        assert missing == [{"method": "GET", "path": "/admin-api/system/undeclared-probe"}]
        denials = json.loads((matrix_dir / "anonymous-matrix.json").read_text(encoding="utf-8"))
        assert sorted(
            (row["method"], row["route"], row["http"], row["code"]) for row in denials
        ) == [
            ("GET", "/admin-api/system/undeclared-probe", 200, 1_004_001),
            ("PUT", "/admin-api/system/oauth2/client/update", 200, 1_004_001),
        ]
        assert state["oauth_put_calls"] == 2

        # 12. ui.close() 命中真实 VbenModal 关闭按钮（:scope > button:has(svg.lucide-x)）并等待弹窗隐藏。
        ui_mjs = repo_root / "dushan-test/tools/frontend-audit/ui.mjs"
        close_check = subprocess.run(
            [
                node_exe,
                "--input-type=module",
                "-e",
                (
                    f"import assert from 'node:assert/strict'; "
                    f"import {{ pathToFileURL }} from 'node:url'; "
                    f"import {{ controls }} from {json.dumps(ui_mjs.as_uri())}; "
                    f"const {{ chromium }} = await import(pathToFileURL({json.dumps(playwright_entry)}).href); "
                    "const browser = await chromium.launch({ channel: 'chrome', headless: true }); "
                    "try { "
                    "  const page = await browser.newPage(); "
                    "  await page.setContent("
                    '    \'<div role="dialog"><div><button type="button">内部按钮</button></div>\''
                    "    + '<button type=\"button\" onclick=\"this.parentElement.style.display=\\'none\\'\">'"
                    "    + '<svg class=\"lucide lucide-x\"></svg></button></div>'"
                    "  ); "
                    "  const ui = controls(page, assert); "
                    "  await ui.close(); "
                    "  assert.equal(await page.getByRole('dialog').isVisible(), false); "
                    "} finally { await browser.close(); }"
                ),
            ],
            cwd=tmp_path,
            capture_output=True,
            text=True,
            encoding="utf-8",
            timeout=30,
        )
        assert close_check.returncode == 0, close_check.stderr
    finally:
        srv.shutdown()
        srv.server_close()


@pytest.mark.asyncio
async def test_register_audit_host_handlers_uses_application_context_and_binds_di(config_dir):
    """用真实 ApplicationContext、DiContainer 与 JobRegistry 验证无外层执行上下文时注册专用处理器生效。"""
    from datetime import UTC, datetime
    from types import SimpleNamespace

    from fastapi import FastAPI

    from framework.starter_config.provider.bootstrap_config_provider import (
        BootstrapConfigProvider,
    )
    from framework.starter_config.provider.config_provider import ConfigProvider
    from framework.starter_di.config.di_settings import DiSettings
    from framework.starter_di.context.application_context import ApplicationContext
    from framework.starter_di.core.di_container import DiContainer
    from framework.starter_di.definitions.constants.di_error_codes import DiErrorCodes
    from framework.starter_di.exception.di_exception import DiException
    from framework.starter_job.core.job_registry import JobRegistry
    from framework.starter_job.model.job_definition import JobDefinition
    from framework.starter_mq.public import MQService

    provider = ConfigProvider(BootstrapConfigProvider.load(config_dir(), environ={}), [])
    mq_service = MQService()
    app_ctx = ApplicationContext(
        DiContainer(
            (),
            configuration=provider,
            settings=ConfigFactory.build(DiSettings, "di"),
            enabled_modules=frozenset(),
            instances={MQService: mq_service},
        )
    )
    await app_ctx.startup()
    app_ctx.mark_ready()
    try:
        # 确认在 lifespan yield 等效状态下直接调用 container.get 会抛 CONTEXT_MISSING。
        with pytest.raises(DiException) as exc_info:
            app_ctx.container.get(MQService)
        assert exc_info.value.error_code == DiErrorCodes.CONTEXT_MISSING

        app = FastAPI()
        app.state.application_context = app_ctx
        app.state.job = SimpleNamespace(registry=JobRegistry((), "UTC"))

        job_keys, consumer_docs = _register_audit_host_handlers(app)
        assert job_keys == ["qa.audit.job", "qa.audit.job.secondary"]
        assert [item["key"] for item in consumer_docs] == [
            "qa.audit.consumer",
            "qa.audit.consumer.secondary",
        ]
        with app_ctx.execution():
            for key in job_keys:
                handler_cls = app.state.job.registry.handlers[key]
                assert handler_cls.__job__.source == "module_infra"
                assert handler_cls.__job__.capability == "infra.job.log.clean"
                resolved = app_ctx.container.get(handler_cls)
                assert isinstance(resolved, handler_cls)
                assert resolved.execute(None, None) == {"ok": True}
                app.state.job.registry.validate(
                    JobDefinition(
                        id=f"probe-{key}",
                        handler_key=key,
                        parameters={},
                        cron="0 0 1 1 *",
                        enabled=True,
                        revision=uuid4().hex,
                        effective_at=datetime.now(UTC),
                        max_instances=1,
                        timeout_seconds=30.0,
                        max_retries=0,
                        retry_seconds=1.0,
                        retry_backoff=1.0,
                        stop_after_failure=False,
                    )
                )
            assert {item.key for item in app_ctx.container.get(MQService).declarations} >= {
                "qa.audit.consumer",
                "qa.audit.consumer.secondary",
            }
    finally:
        await app_ctx.shutdown()
        provider.close()


def test_audit_download_error_datasource_delete_roles_revision_and_ws_session_reset(tmp_path):
    """覆盖无头浏览器场景：下载 JSON 业务错、数据源单删、角色权限修订同步（含筛选单跑）与 Pinia 会话重置。"""
    import http.server
    import threading
    from urllib.parse import parse_qs, urlsplit

    repo_root = Path(__file__).resolve().parents[2]
    run_mjs = repo_root / "dushan-test/tools/frontend-audit/run.mjs"
    node_exe = shutil.which("node")
    assert node_exe is not None, "测试需要 node 可执行文件"

    playwright_entry = os.environ.get("PLAYWRIGHT_ENTRY")
    if playwright_entry is None:
        candidate = (
            repo_root
            / "dushan-frontend/node_modules/.pnpm/playwright@1.60.0/node_modules/playwright/index.mjs"
        )
        if candidate.is_file():
            playwright_entry = str(candidate)
    if playwright_entry is None:
        pytest.skip("当前环境未安装本地 Playwright")

    temp_root = tmp_path / "Temp"
    res_root = temp_root / "test-resources"
    work_dir = temp_root / "audit-scenarios"
    for folder in (res_root, work_dir):
        folder.mkdir(parents=True)

    run_id = "run_scenario_01"
    audit_run_id = "audit_scenario_01"
    instance_token = "inst_scenario_01"
    redis_run_id = "redis_scenario_01"
    build_id = "build_scenario_01"
    admin_password = "ScenarioAdmin!1"

    manifest_path = res_root / "resources.json"
    manifest_path.write_text(
        json.dumps(
            {
                "schema_version": 2,
                "run_id": run_id,
                "resource_root": str(res_root),
                "mysql_port": 39921,
                "redis_port": 39922,
                "redis_run_id": redis_run_id,
                "allowed_redis_dbs": [0],
            }
        ),
        encoding="utf-8",
    )

    state = {
        "auth_revision": 10,
        "role_counter": 100,
        "user_counter": 200,
        "roles": {},
        "users": {},
        "role_menus": {},
        "user_roles": {},
        "data_sources": {"501": {"id": "501", "name": "QA本机MySQL"}},
        "data_source_delete_list_calls": 0,
        "admin_password_reset_calls": 0,
        "download_json_error": False,
        "oauth_ttl": 20,
        "token_seq": 0,
        "ws_broadcast_markers": [],
    }

    def render_app_html() -> str:
        trigger_bad_download = "true" if state["download_json_error"] else "false"
        return f"""<!doctype html>
<html>
  <head><meta charset="utf-8"><title>Audit Scenario Stub</title></head>
  <body>
    <div id="app"></div>
    <section id="login-view" style="display:none">
      <input type="text" placeholder="请输入用户名" />
      <input type="password" placeholder="密码" />
      <button type="button" id="login-btn">login</button>
    </section>
    <main id="__vben_main_content" style="display:none">
      <section id="view-generic">
        <button type="button" id="clear-btn">清空当前库</button>
        <div id="clear-dialog" role="alertdialog" aria-labelledby="clear-title" style="display:none">
          <h2 id="clear-title">清空当前 Redis 库</h2>
          <p>FLUSHDB</p>
          <input type="text" placeholder="请输入 CLEAR" />
          <button type="button" id="cancel-clear-btn">取消</button>
        </div>
      </section>
      <section id="view-users" style="display:none">
        <h1>用户管理</h1>
        <table id="user-table"><tbody></tbody></table>
      </section>
      <section id="view-profile" style="display:none">
        <button type="button" role="tab" id="tab-pwd">修改密码</button>
        <input type="password" placeholder="请输入旧密码" />
        <input type="password" placeholder="请输入新密码" />
        <input type="password" placeholder="请再次输入新密码" />
        <button type="button" id="submit-pwd">修改密码</button>
      </section>
      <section id="view-datasource" style="display:none">
        <table id="ds-table">
          <tbody>
            <tr rowid="501">
              <td>QA本机MySQL</td>
              <td><button type="button" id="ds-del-501">删除</button></td>
            </tr>
          </tbody>
        </table>
        <div class="el-popconfirm" id="ds-pop" style="display:none">
          <button type="button" id="ds-pop-confirm">确定</button>
        </div>
      </section>
      <section id="view-websocket" style="display:none">
        <span>已连接</span>
        <textarea id="ws-direct"></textarea>
        <textarea id="ws-broadcast"></textarea>
        <textarea id="ws-target"></textarea>
        <button type="button" id="ws-broadcast-btn">向同类用户全体广播（仅调试连接）</button>
        <div class="el-card">
          <div>接收日志</div>
          <div id="ws-log"></div>
        </div>
      </section>
    </main>
    <script>
      // 模拟真实 Pinia accessStore：令牌一旦水合进内存，仅清除 localStorage 不会清空内存令牌。
      let memoryAccessToken = localStorage.getItem('stub_token') || '';
      const route = {{ value: {{ path: '/' }} }};
      let refreshTimer = null;

      function showOnly(id) {{
        for (const el of document.querySelectorAll('main > section')) {{
          el.style.display = el.id === id ? 'block' : 'none';
        }}
      }}

      async function syncRoute() {{
        const raw = window.location.hash.startsWith('#') ? window.location.hash.slice(1) : '/';
        if (raw.startsWith('/auth/login') && memoryAccessToken) {{
          window.location.hash = '#/home';
          return;
        }}
        route.value.path = raw || '/';
        const onAuth = route.value.path.startsWith('/auth/');
        document.querySelector('#login-view').style.display = onAuth ? 'block' : 'none';
        document.querySelector('#__vben_main_content').style.display = onAuth ? 'none' : 'block';
        if (onAuth) return;
        if (memoryAccessToken) {{
          fetch('/admin-api/system/auth/get-permission-info', {{
            headers: {{ Authorization: 'Bearer ' + memoryAccessToken }}
          }});
        }}
        if (route.value.path === '/system/user') {{
          showOnly('view-users');
          if (memoryAccessToken) {{
            fetch('/admin-api/system/user/page?page=1&pageSize=20', {{
              headers: {{ Authorization: 'Bearer ' + memoryAccessToken }}
            }}).then(response => response.json()).then(body => {{
              const rows = document.querySelector('#user-table tbody');
              rows.replaceChildren();
              for (const item of body.data.items) {{
                const row = rows.insertRow();
                row.setAttribute('rowid', item.id);
                row.insertCell().textContent = item.id;
              }}
            }});
          }}
        }} else if (route.value.path === '/profile') {{
          showOnly('view-profile');
        }} else if (route.value.path === '/infra/dataSourceConfig') {{
          showOnly('view-datasource');
        }} else if (route.value.path === '/infra/webSocket') {{
          showOnly('view-websocket');
          if (memoryAccessToken && refreshTimer === null) {{
            refreshTimer = setTimeout(async () => {{
              const resp = await fetch('/admin-api/system/auth/refresh-token', {{
                method: 'POST',
                headers: {{ Authorization: 'Bearer ' + memoryAccessToken }}
              }});
              const body = await resp.json();
              if (body.code === 0) {{
                memoryAccessToken = body.data.accessToken;
                localStorage.setItem('stub_token', memoryAccessToken);
              }}
            }}, 400);
          }}
        }} else {{
          showOnly('view-generic');
        }}
      }}

      window.addEventListener('hashchange', syncRoute);
      syncRoute();
      document.querySelector('#app').__vue_app__ = {{
        config: {{ globalProperties: {{ $router: {{ currentRoute: route }} }} }}
      }};

      document.querySelector('#login-btn').addEventListener('click', async () => {{
        const username = document.querySelector('input[placeholder="请输入用户名"]').value;
        const password = document.querySelector('input[placeholder="密码"]').value;
        const res = await fetch('/admin-api/system/auth/login', {{
          method: 'POST',
          headers: {{ 'Content-Type': 'application/json' }},
          body: JSON.stringify({{ username, password }}),
        }});
        const body = await res.json();
        if (body.code === 0) {{
          memoryAccessToken = body.data.accessToken;
          localStorage.setItem('stub_token', memoryAccessToken);
          window.location.hash = '#/home';
          syncRoute();
        }}
      }});

      document.querySelector('#clear-btn').addEventListener('click', async () => {{
        if ({trigger_bad_download}) {{
          await fetch('/admin-api/infra/codegen/download?tableId=1', {{
            headers: {{ Authorization: 'Bearer ' + memoryAccessToken }}
          }});
        }}
        document.querySelector('#clear-dialog').style.display = 'block';
      }});
      document.querySelector('#cancel-clear-btn').addEventListener('click', () => {{
        document.querySelector('#clear-dialog').style.display = 'none';
      }});

      document.querySelector('#submit-pwd').addEventListener('click', async () => {{
        const oldPassword = document.querySelector('input[placeholder="请输入旧密码"]').value;
        const newPassword = document.querySelector('input[placeholder="请输入新密码"]').value;
        await fetch('/admin-api/system/user/profile/update-password', {{
          method: 'PUT',
          headers: {{
            Authorization: 'Bearer ' + memoryAccessToken,
            'Content-Type': 'application/json',
          }},
          body: JSON.stringify({{ oldPassword, newPassword }}),
        }});
      }});

      document.querySelector('#ds-del-501').addEventListener('click', () => {{
        document.querySelector('#ds-pop').style.display = 'block';
      }});
      document.querySelector('#ds-pop-confirm').addEventListener('click', async () => {{
        const resp = await fetch('/admin-api/infra/data-source/delete?id=501', {{
          method: 'DELETE',
          headers: {{ Authorization: 'Bearer ' + memoryAccessToken }},
        }});
        const body = await resp.json();
        if (body.code === 0) {{
          document.querySelector('tr[rowid="501"]')?.remove();
        }}
        document.querySelector('#ds-pop').style.display = 'none';
      }});

      document.querySelector('#ws-broadcast-btn').addEventListener('click', async () => {{
        const text = document.querySelector('#ws-broadcast').value;
        const resp = await fetch('/admin-api/infra/websocket/broadcast', {{
          method: 'POST',
          headers: {{
            Authorization: 'Bearer ' + memoryAccessToken,
            'Content-Type': 'application/json',
          }},
          body: text,
        }});
        const body = await resp.json();
        if (body.code === 0) {{
          const line = document.createElement('div');
          line.textContent = text;
          document.querySelector('#ws-log').appendChild(line);
        }}
      }});
    </script>
  </body>
</html>"""

    binding_doc: dict[str, object] = {}

    admin_user_id = "10100000010001"
    issued_users: dict[str, str] = {}

    class ScenarioStubHandler(http.server.BaseHTTPRequestHandler):
        def log_message(self, fmt, *args):
            pass

        def _send_json(self, payload, status=200):
            raw = json.dumps(payload).encode("utf-8")
            self.send_response(status)
            self.send_header("Content-Type", "application/json; charset=utf-8")
            self.send_header("Content-Length", str(len(raw)))
            self.end_headers()
            self.wfile.write(raw)

        def _actor_user(self):
            uid = issued_users[self.headers["Authorization"]]
            if uid == admin_user_id:
                return None
            return state["users"][uid]

        def do_GET(self):
            if self.path == "/openapi.json":
                self._send_json(
                    {
                        "paths": {
                            "/admin-api/infra/data-source/delete": {"delete": {}},
                            "/admin-api/infra/data-source/get": {"get": {}},
                        },
                        "components": {"schemas": {}},
                    }
                )
                return
            parsed = urlsplit(self.path)
            query = parse_qs(parsed.query)
            if parsed.path == "/admin-api/__test_binding":
                self._send_json(binding_doc)
                return
            if parsed.path == "/admin-api/system/auth/get-permission-info":
                actor_user = self._actor_user()
                if actor_user is not None:
                    role_ids = state["user_roles"].get(actor_user["id"], [])
                    role_codes = [state["roles"][rid]["code"] for rid in role_ids]
                    self._send_json(
                        {
                            "code": 0,
                            "data": {
                                "user": {
                                    "id": actor_user["id"],
                                    "username": actor_user["username"],
                                },
                                "roles": role_codes,
                                "permissions": ["system:user:query"],
                                "menus": [],
                            },
                        }
                    )
                    return
                self._send_json(
                    {
                        "code": 0,
                        "data": {
                            "user": {"id": admin_user_id, "username": "admin"},
                            "roles": ["super_admin"],
                            "permissions": ["*:*:*"],
                            "menus": [],
                        },
                    }
                )
                return
            if parsed.path == "/admin-api/infra/codegen/download":
                # 模拟下载端点以 HTTP 200 返回 JSON 业务错误。
                self._send_json({"code": 1_001_001_000, "message": "导出失败"})
                return
            if parsed.path == "/admin-api/system/permission/role/get":
                rid = query["id"][0]
                role = state["roles"][rid]
                self._send_json(
                    {
                        "code": 0,
                        "data": {**role, "authorizationRevision": state["auth_revision"]},
                    }
                )
                return
            if parsed.path == "/admin-api/system/permission/menu/list":
                self._send_json(
                    {
                        "code": 0,
                        "data": [
                            {"id": "10", "parentId": "0", "permission": ""},
                            {"id": "11", "parentId": "10", "permission": "system:user:query"},
                        ],
                    }
                )
                return
            if parsed.path == "/admin-api/system/permission/list-role-menus":
                rid = query["roleId"][0]
                self._send_json(
                    {
                        "code": 0,
                        "data": {
                            "roleId": rid,
                            "menuIds": list(state["role_menus"].get(rid, [])),
                            "authorizationRevision": state["auth_revision"],
                        },
                    }
                )
                return
            if parsed.path == "/admin-api/system/permission/list-user-roles":
                uid = query["userId"][0]
                self._send_json(
                    {
                        "code": 0,
                        "data": {
                            "userId": uid,
                            "roleIds": list(state["user_roles"].get(uid, [])),
                            "authorizationRevision": state["auth_revision"],
                        },
                    }
                )
                return
            if parsed.path == "/admin-api/system/user/page":
                actor_user = self._actor_user()
                items = [actor_user] if actor_user is not None else []
                self._send_json({"code": 0, "data": {"items": items, "total": len(items)}})
                return
            if parsed.path == "/admin-api/system/user/get":
                actor_user = self._actor_user()
                if actor_user is not None and query["id"][0] != actor_user["id"]:
                    self._send_json({"code": 0, "data": None})
                    return
                self._send_json({"code": 0, "data": actor_user})
                return
            if parsed.path == "/admin-api/infra/data-source/get":
                ds_id = query["id"][0]
                if ds_id not in state["data_sources"]:
                    self._send_json({"code": 1_001_009_000, "message": "数据源配置不存在"})
                    return
                self._send_json({"code": 0, "data": state["data_sources"][ds_id]})
                return
            if parsed.path == "/admin-api/system/oauth2/client/get":
                self._send_json(
                    {
                        "code": 0,
                        "data": {
                            "id": query["id"][0],
                            "clientId": "default",
                            "accessTokenValiditySeconds": state["oauth_ttl"],
                        },
                    }
                )
                return
            html = render_app_html().encode("utf-8")
            self.send_response(200)
            self.send_header("Content-Type", "text/html; charset=utf-8")
            self.send_header("Content-Length", str(len(html)))
            self.end_headers()
            self.wfile.write(html)

        def do_POST(self):
            import time

            parsed = urlsplit(self.path)
            length = int(self.headers.get("Content-Length", "0"))
            raw = self.rfile.read(length) if length > 0 else b""
            body = json.loads(raw.decode("utf-8")) if raw else {}
            if parsed.path == "/admin-api/system/auth/login":
                username = body.get("username")
                password = body.get("password")
                state["token_seq"] += 1
                expires_ms = int((time.time() + state["oauth_ttl"]) * 1000)
                if username == "admin" and password == admin_password:
                    token = f"admin-tok-{state['token_seq']}"
                    issued_users[f"Bearer {token}"] = admin_user_id
                    self._send_json(
                        {
                            "code": 0,
                            "data": {
                                "userId": admin_user_id,
                                "accessToken": token,
                                "expiresTime": expires_ms,
                            },
                        }
                    )
                    return
                for user in state["users"].values():
                    if user["username"] == username and user["password"] == password:
                        token = f"user:{user['id']}:{state['token_seq']}"
                        issued_users[f"Bearer {token}"] = user["id"]
                        self._send_json(
                            {
                                "code": 0,
                                "data": {
                                    "userId": user["id"],
                                    "accessToken": token,
                                    "expiresTime": expires_ms,
                                },
                            }
                        )
                        return
                self._send_json({"code": 401, "message": "口令错误"})
                return
            if parsed.path == "/admin-api/system/auth/refresh-token":
                user_id = issued_users[self.headers["Authorization"]]
                state["token_seq"] += 1
                token = f"refreshed-tok-{state['token_seq']}"
                issued_users[f"Bearer {token}"] = user_id
                self._send_json(
                    {
                        "code": 0,
                        "data": {"accessToken": token, "userId": user_id},
                    }
                )
                return
            if parsed.path == "/admin-api/system/permission/role/create":
                from pydantic import ValidationError

                from module_system.controller.admin.permission.vo.role.role_save_req_vo import (
                    RoleSaveReqVO,
                )

                try:
                    RoleSaveReqVO.model_validate(body)
                except ValidationError:
                    self._send_json({"code": 422, "message": "Invalid request parameters"})
                    return
                state["role_counter"] += 1
                rid = str(state["role_counter"])
                state["roles"][rid] = {
                    "id": rid,
                    "name": body["name"],
                    "code": body["code"],
                    "dataScope": 1,
                }
                state["role_menus"][rid] = []
                self._send_json({"code": 0, "data": rid})
                return
            if parsed.path == "/admin-api/system/user/create":
                from pydantic import ValidationError

                from module_system.controller.admin.user.vo.user.user_create_req_vo import (
                    UserCreateReqVO,
                )

                try:
                    UserCreateReqVO.model_validate(body)
                except ValidationError:
                    self._send_json({"code": 422, "message": "Invalid request parameters"})
                    return
                state["user_counter"] += 1
                uid = str(state["user_counter"])
                state["users"][uid] = {
                    "id": uid,
                    "username": body["username"],
                    "password": body["password"],
                }
                state["user_roles"][uid] = []
                self._send_json({"code": 0, "data": uid})
                return
            if parsed.path in {
                "/admin-api/system/permission/assign-role-data-scope",
                "/admin-api/system/permission/assign-role-menu",
                "/admin-api/system/permission/assign-user-role",
            }:
                from pydantic import ValidationError

                from module_system.controller.admin.permission.vo.permission.permission_assign_role_data_scope_req_vo import (
                    PermissionAssignRoleDataScopeReqVO,
                )
                from module_system.controller.admin.permission.vo.permission.permission_assign_role_menu_req_vo import (
                    PermissionAssignRoleMenuReqVO,
                )
                from module_system.controller.admin.permission.vo.permission.permission_assign_user_role_req_vo import (
                    PermissionAssignUserRoleReqVO,
                )

                if self._actor_user() is not None:
                    self._send_json({"code": 1_004_007, "message": "无权限"})
                    return
                vo_map = {
                    "/admin-api/system/permission/assign-role-data-scope": PermissionAssignRoleDataScopeReqVO,
                    "/admin-api/system/permission/assign-role-menu": PermissionAssignRoleMenuReqVO,
                    "/admin-api/system/permission/assign-user-role": PermissionAssignUserRoleReqVO,
                }
                try:
                    vo_map[parsed.path].model_validate(body)
                except ValidationError:
                    self._send_json({"code": 422, "message": "Invalid request parameters"})
                    return
                if body["authorizationRevision"] != state["auth_revision"]:
                    self._send_json({"code": 409, "message": "授权版本冲突"}, 200)
                    return
                if parsed.path.endswith("/assign-role-data-scope"):
                    state["roles"][body["roleId"]]["dataScope"] = body["dataScope"]
                elif parsed.path.endswith("/assign-role-menu"):
                    state["role_menus"][body["roleId"]] = list(body["menuIds"])
                elif parsed.path.endswith("/assign-user-role"):
                    state["user_roles"][body["userId"]] = list(body["roleIds"])
                state["auth_revision"] += 1
                self._send_json({"code": 0, "data": True})
                return
            if parsed.path == "/admin-api/infra/websocket/broadcast":
                state["ws_broadcast_markers"].append(body)
                self._send_json({"code": 0, "data": {"accepted": 1}})
                return
            self._send_json({"code": 0, "data": True})

        def do_PUT(self):
            parsed = urlsplit(self.path)
            length = int(self.headers.get("Content-Length", "0"))
            raw = self.rfile.read(length) if length > 0 else b""
            body = json.loads(raw.decode("utf-8")) if raw else {}
            if parsed.path == "/admin-api/system/user/profile/update-password":
                actor_user = self._actor_user()
                assert actor_user is not None
                assert actor_user["password"] == body["oldPassword"]
                actor_user["password"] = body["newPassword"]
                self._send_json({"code": 0, "data": True})
                return
            if parsed.path == "/admin-api/system/user/update-password":
                assert self._actor_user() is None
                uid = str(body["id"])
                assert uid in state["users"]
                state["users"][uid]["password"] = body["password"]
                state["admin_password_reset_calls"] += 1
                # 模拟真实后端 AdminUserServiceImpl.update_user_password 推进全局授权版本。
                state["auth_revision"] += 1
                self._send_json({"code": 0, "data": True})
                return
            self._send_json({"code": 0, "data": True})

        def do_DELETE(self):
            parsed = urlsplit(self.path)
            query = parse_qs(parsed.query)
            if parsed.path == "/admin-api/infra/data-source/delete-list":
                state["data_source_delete_list_calls"] += 1
                self._send_json({"code": 404, "message": "not found"}, 404)
                return
            if parsed.path == "/admin-api/infra/data-source/delete":
                state["data_sources"].pop(query["id"][0], None)
                self._send_json({"code": 0, "data": True})
                return
            if parsed.path == "/admin-api/system/user/delete":
                uid = query["id"][0]
                state["users"].pop(uid, None)
                state["user_roles"].pop(uid, None)
                self._send_json({"code": 0, "data": True})
                return
            if parsed.path == "/admin-api/system/permission/role/delete":
                rid = query["id"][0]
                state["roles"].pop(rid, None)
                state["role_menus"].pop(rid, None)
                self._send_json({"code": 0, "data": True})
                return
            self._send_json({"code": 0, "data": True})

    srv = http.server.ThreadingHTTPServer(("127.0.0.1", 0), ScenarioStubHandler)
    thread = threading.Thread(target=srv.serve_forever, daemon=True)
    thread.start()
    port = srv.server_address[1]
    try:
        origin = f"http://localhost:{port}"
        binding_doc.update(
            {
                "auditRunId": audit_run_id,
                "instanceToken": instance_token,
                "buildId": build_id,
                "basePath": "/",
                "resourceRunId": run_id,
                "resourceRoot": str(res_root),
                "origin": origin,
                "apiPort": port,
                "webPort": port,
                "database": "scenario_stub_db",
                "mysqlPort": 39921,
                "redisPort": 39922,
                "redisRunId": redis_run_id,
                "redisDb": 0,
                "lockHeld": True,
            }
        )
        server_doc = {
            **binding_doc,
            "resourceManifest": str(manifest_path),
            "workDir": str(work_dir),
            "adminPassword": admin_password,
        }
        (work_dir / "server.json").write_text(json.dumps(server_doc), encoding="utf-8")
        valid_meta = {
            "auditRunId": audit_run_id,
            "instanceToken": instance_token,
            "buildId": build_id,
            "origin": origin,
            "basePath": "/",
            "database": "scenario_stub_db",
        }
        for fname, payload in (
            ("core-state.json", {"_meta": valid_meta}),
            ("accounts-state.json", {"_meta": valid_meta}),
            ("content-state.json", {"_meta": valid_meta}),
            ("admin-state.json", {"_meta": valid_meta}),
            (
                "infra-state.json",
                {
                    "_meta": valid_meta,
                    "dataSource": {"id": "501", "record": {"id": "501", "name": "QA本机MySQL"}},
                },
            ),
        ):
            (work_dir / fname).write_text(json.dumps(payload), encoding="utf-8")

        base_env = dict(
            os.environ,
            DUSHAN_AUDIT_WORKDIR=str(work_dir),
            PLAYWRIGHT_ENTRY=playwright_entry,
            TEMP=str(tmp_path),
            TMP=str(tmp_path),
            TMPDIR=str(tmp_path),
        )
        for key in (
            "DUSHAN_AUDIT_SERVER",
            "DUSHAN_AUDIT_BROWSER",
            "DUSHAN_AUDIT_PROFILE",
            "DUSHAN_AUDIT_CASE_FILTER",
        ):
            base_env.pop(key, None)

        def run_phase(phase_name: str, evidence: str, extra_env: dict[str, str] | None = None):
            env = {**base_env, **(extra_env or {})}
            return subprocess.run(
                [node_exe, str(run_mjs), phase_name, evidence],
                cwd=tmp_path,
                env=env,
                capture_output=True,
                text=True,
                encoding="utf-8",
                timeout=60,
            )

        # 1. 下载端点以 HTTP 200 返回 JSON 业务错不得误判为二进制成功。
        state["download_json_error"] = True
        bad_dl = run_phase(
            "primary-finish",
            "download-json-error",
            {"DUSHAN_AUDIT_CASE_FILTER": "缓存管理"},
        )
        state["download_json_error"] = False
        assert bad_dl.returncode != 0
        dl_results = json.loads(
            (work_dir / "browser/download-json-error/results.json").read_text(encoding="utf-8")
        )
        assert dl_results[0]["status"] == "failed"
        assert any(r.get("code") == 1_001_001_000 for r in dl_results[0]["requests"])

        # 2. 先正常登录建立持久会话，随后测 delete-matrix 仅对数据源执行单删 + 1001009000 回读、零 delete-list。
        seed_login = run_phase(
            "primary-finish",
            "seed-login",
            {"DUSHAN_AUDIT_CASE_FILTER": "缓存管理"},
        )
        assert seed_login.returncode == 0, seed_login.stdout + seed_login.stderr

        ds_del = run_phase(
            "delete-matrix",
            "datasource-single-delete",
            {"DUSHAN_AUDIT_CASE_FILTER": "^数据源："},
        )
        assert ds_del.returncode == 0, ds_del.stdout + ds_del.stderr
        assert state["data_source_delete_list_calls"] == 0
        assert "501" not in state["data_sources"]

        # 3. auth-roles 全链路：强制校验 assign-role-data-scope 必填 authorizationRevision、
        #    assign-user-role 推进全局版本后安全还原、以及 about:blank 释放 Pinia 内存后新密码登录。
        roles_run = run_phase("auth-roles", "auth-roles-e2e")
        assert roles_run.returncode == 0, roles_run.stdout + roles_run.stderr
        roles_results = json.loads(
            (work_dir / "browser/auth-roles-e2e/results.json").read_text(encoding="utf-8")
        )
        assert len(roles_results) == 3
        assert all(item["status"] == "passed" for item in roles_results)
        assert state["users"] == {} and state["roles"] == {}

        # 3b. 单跑筛选“新密码登录”：仅匹配第 3 条用例以触发管理员改密回退，
        #     验证推进全局授权版本后同步 assignedState，收尾不得报版本冲突。
        revision_before_reset = state["auth_revision"]
        only_new_login = run_phase(
            "auth-roles",
            "auth-roles-only-new-login",
            {"DUSHAN_AUDIT_CASE_FILTER": "^认证：新密码登录有效$"},
        )
        assert only_new_login.returncode == 0, only_new_login.stdout + only_new_login.stderr
        only_new_login_results = json.loads(
            (work_dir / "browser/auth-roles-only-new-login/results.json").read_text(
                encoding="utf-8"
            )
        )
        assert len(only_new_login_results) == 1
        assert only_new_login_results[0]["status"] == "passed"
        assert state["admin_password_reset_calls"] == 1
        assert state["auth_revision"] == revision_before_reset + 5
        assert state["users"] == {} and state["roles"] == {}

        # 3c. 单跑筛选“修改密码”：独立登录后经个人中心改密并安全还原角色菜单。
        only_update_pwd = run_phase(
            "auth-roles",
            "auth-roles-only-update-pwd",
            {"DUSHAN_AUDIT_CASE_FILTER": "^个人密码：修改后用新密码登录$"},
        )
        assert only_update_pwd.returncode == 0, only_update_pwd.stdout + only_update_pwd.stderr
        only_update_pwd_results = json.loads(
            (work_dir / "browser/auth-roles-only-update-pwd/results.json").read_text(
                encoding="utf-8"
            )
        )
        assert len(only_update_pwd_results) == 1
        assert only_update_pwd_results[0]["status"] == "passed"
        assert state["admin_password_reset_calls"] == 1
        assert state["users"] == {} and state["roles"] == {}

        # 4. websocket 短寿命重建会话：Pinia 内存有旧令牌时经 about:blank 释放、签发短寿命新令牌并续期收广播。
        ws_run = run_phase(
            "websocket",
            "websocket-pinia-reset",
            {"DUSHAN_AUDIT_CASE_FILTER": "令牌真实过期"},
        )
        assert ws_run.returncode == 0, ws_run.stdout + ws_run.stderr
        assert len(state["ws_broadcast_markers"]) == 1
        assert (work_dir / "browser/websocket-pinia-reset/after-expiry.txt").is_file()
    finally:
        srv.shutdown()
        srv.server_close()


def test_frontend_audit_ui_locators_match_current_frontend_copy():
    """静态校验走查脚本关键界面文字定位与现行前端源码一致，并拦截漏导出的文件 API。"""
    repo_root = Path(__file__).resolve().parents[2]
    audit_dir = repo_root / "dushan-test/tools/frontend-audit"
    fe_src = repo_root / "dushan-frontend/apps/web-ele/src"
    fe_pkgs = repo_root / "dushan-frontend/packages"

    # 1. 定时任务表单 CRON 占位符与 job/data.ts 对齐（五段表达式）
    job_data = (fe_src / "views/infra/job/data.ts").read_text(encoding="utf-8")
    page_locale = json.loads((fe_src / "locales/langs/zh-CN/page.json").read_text(encoding="utf-8"))
    cron_block = re.search(
        r"component:\s*markRaw\(CronTab\)[\s\S]*?placeholder:\s*\$t\('page\.infra\.job\.(\w+)'\)"
        r"[\s\S]*?fieldName:\s*'cronExpression'",
        job_data,
    )
    assert cron_block is not None, "未能从 views/infra/job/data.ts 解析 cronExpression 占位符"
    expected_cron_placeholder = page_locale["infra"]["job"][cron_block.group(1)]
    for script_name in ("infra-crud.mjs", "remaining-actions.mjs"):
        script_text = (audit_dir / script_name).read_text(encoding="utf-8")
        assert (
            f"getByPlaceholder('{expected_cron_placeholder}', {{ exact: true }})" in script_text
        ), f"{script_name} 的 CRON 占位符定位与前端 {expected_cron_placeholder!r} 不一致"
        assert "getByPlaceholder('请输入 CRON 表达式'" not in script_text, (
            f"{script_name} 残留旧的 CRON 占位符定位"
        )

    # 2. 用户导入弹窗按钮文案与 import-form.vue 的 :confirm-text 对齐
    import_form = (fe_src / "views/system/user/modules/import-form.vue").read_text(encoding="utf-8")
    ui_locale = json.loads(
        (fe_pkgs / "locales/src/langs/zh-CN/ui.json").read_text(encoding="utf-8")
    )
    confirm_expr = re.search(
        r":confirm-text=\"\s*importResult\s*\?\s*\$t\('ui\.widgets\.search\.(\w+)'\)"
        r"\s*:\s*\$t\('page\.system\.user\.(\w+)'\)\s*\"",
        import_form,
    )
    assert confirm_expr is not None, "未能从 import-form.vue 解析确认/关闭按钮文案"
    close_btn_text = ui_locale["widgets"]["search"][confirm_expr.group(1)]
    submit_btn_text = page_locale["system"]["user"][confirm_expr.group(2)]

    messages_import = (audit_dir / "messages-import.mjs").read_text(encoding="utf-8")
    import_block_end = messages_import.index("await test('通知：")
    user_import_block = messages_import[:import_block_end]
    assert f"name: '{submit_btn_text}', exact: true" in user_import_block
    assert f"name: '{close_btn_text}', exact: true" in user_import_block
    assert "name: '确认', exact: true" not in user_import_block

    unattended_fixes = (audit_dir / "unattended-fixes.mjs").read_text(encoding="utf-8")
    assert f"name: '{submit_btn_text}', exact: true" in unattended_fixes

    # 3. 兜底页面文案与 packages/locales zh-CN/ui.json 对齐
    coming_soon = ui_locale["fallback"]["comingSoon"]
    page_not_found = ui_locale["fallback"]["pageNotFound"]
    pages_mjs = (audit_dir / "pages.mjs").read_text(encoding="utf-8")
    assert f"snapshot.includes('{coming_soon}')" in pages_mjs
    assert f"snapshot.includes('{page_not_found}')" in pages_mjs
    assert "snapshot.includes('页面不存在')" not in pages_mjs

    # 4. 登录表单占位符与提交按钮 aria-label 与现行认证组件对齐
    auth_locale = json.loads(
        (fe_pkgs / "locales/src/langs/zh-CN/authentication.json").read_text(encoding="utf-8")
    )
    login_component = (fe_pkgs / "effects/common-ui/src/ui/authentication/login.vue").read_text(
        encoding="utf-8"
    )
    assert 'aria-label="login"' in login_component
    username_tip = auth_locale["usernameTip"]
    password_placeholder = auth_locale["password"]
    for script_path in (
        audit_dir / "run.mjs",
        audit_dir / "auth-roles.mjs",
        repo_root / "dushan-test/tools/qr-login-browser.mjs",
    ):
        text = script_path.read_text(encoding="utf-8")
        assert f"getByPlaceholder('{username_tip}'" in text, f"{script_path.name} 缺少用户名占位符"
        assert "name: 'login', exact: true" in text, f"{script_path.name} 缺少登录按钮定位"
        if script_path.name != "qr-login-browser.mjs":
            assert f"getByPlaceholder('{password_placeholder}', {{ exact: true }})" in text

    # 5. 所有走查脚本使用到的 node:fs/promises API 必须已显式导入或声明
    fs_helpers = ("readFile", "writeFile", "mkdir", "rm", "rename", "stat", "readdir")
    for script_path in sorted(audit_dir.glob("*.mjs")):
        text = script_path.read_text(encoding="utf-8")
        declared: set[str] = set()
        for match in re.finditer(r"import\s+\{([^}]+)\}\s+from", text):
            for token in match.group(1).split(","):
                item = token.strip()
                if " as " in item:
                    item = item.split(" as ", 1)[1].strip()
                if item:
                    declared.add(item)
        for match in re.finditer(r"(?:function|const|let)\s+(\w+)", text):
            declared.add(match.group(1))
        for symbol in fs_helpers:
            if re.search(rf"(?<![.\w]){symbol}\s*\(", text):
                assert symbol in declared, f"{script_path.name} 调用了未导入的 {symbol}()"


def test_frontend_audit_request_payloads_match_backend_schemas():
    """静态校验走查脚本直接构造的请求体字段集合符合现行后端严格请求模型（无多余字段且必填齐全）。"""
    from module_infra.controller.admin.codegen.vo.codegen_create_list_req_vo import (
        CodegenCreateListReqVO,
    )
    from module_infra.controller.admin.data_source.vo.data_source_config_save_req_vo import (
        DataSourceConfigSaveReqVO,
    )
    from module_system.controller.admin.mail.vo.account.mail_account_save_req_vo import (
        MailAccountSaveReqVO,
    )
    from module_system.controller.admin.oauth2.vo.client.oauth2_client_save_req_vo import (
        OAuth2ClientSaveReqVO,
    )
    from module_system.controller.admin.permission.vo.role.role_save_req_vo import RoleSaveReqVO
    from module_system.controller.admin.sms.vo.channel.sms_channel_save_req_vo import (
        SmsChannelSaveReqVO,
    )
    from module_system.controller.admin.social.vo.client.social_client_save_req_vo import (
        SocialClientSaveReqVO,
    )
    from module_system.controller.admin.user.vo.user.user_create_req_vo import UserCreateReqVO

    repo_root = Path(__file__).resolve().parents[2]
    audit_dir = repo_root / "dushan-test/tools/frontend-audit"

    def extract_top_level_object_keys(
        source: str, anchor: str, block_key: str = "data"
    ) -> set[str]:
        anchor_pos = source.index(anchor)
        tail = source[anchor_pos:]
        match = re.search(rf"\b{block_key}\s*:\s*\{{", tail)
        assert match is not None, f"未在 {anchor!r} 后找到 {block_key} 对象字面量"
        idx = match.end()
        brace_depth = 1
        bracket_depth = 0
        paren_depth = 0
        quote: str | None = None
        escaped = False
        entries: list[str] = []
        current: list[str] = []
        while idx < len(tail) and brace_depth > 0:
            ch = tail[idx]
            idx += 1
            if quote is not None:
                if brace_depth == 1:
                    current.append(ch)
                if escaped:
                    escaped = False
                elif ch == "\\":
                    escaped = True
                elif ch == quote:
                    quote = None
                continue
            if ch in ("'", '"', "`"):
                quote = ch
                if brace_depth == 1:
                    current.append(ch)
                continue
            if ch == "{":
                brace_depth += 1
            elif ch == "}":
                brace_depth -= 1
                if brace_depth == 0:
                    entries.append("".join(current))
                    break
            elif ch == "[":
                bracket_depth += 1
            elif ch == "]":
                bracket_depth -= 1
            elif ch == "(":
                paren_depth += 1
            elif ch == ")":
                paren_depth -= 1
            elif ch == "," and brace_depth == 1 and bracket_depth == 0 and paren_depth == 0:
                entries.append("".join(current))
                current = []
                continue
            if brace_depth == 1:
                current.append(ch)
        assert brace_depth == 0, f"{anchor!r} 后的 {block_key} 对象括号未闭合"
        keys: set[str] = set()
        for raw_entry in entries:
            entry = raw_entry.strip()
            if not entry or entry.startswith("//") or entry.startswith("..."):
                continue
            prop_match = re.match(r"^([A-Za-z_]\w*)\s*(?::|$)", entry)
            if prop_match:
                keys.add(prop_match.group(1))
        return keys

    def assert_keys_match_vo(label: str, keys: set[str], vo_cls: type) -> None:
        schema = vo_cls.model_json_schema(by_alias=True)
        assert schema["additionalProperties"] is False
        allowed = set(schema["properties"].keys())
        required = set(schema["required"]) if "required" in schema else set()
        extra = keys - allowed
        missing = required - keys
        assert not extra, f"{label} 包含模型未定义字段：{sorted(extra)}"
        assert not missing, f"{label} 缺少模型必填字段：{sorted(missing)}"

    # 1. 角色创建请求体严禁携带额外 status 字段
    for script_name in ("diagnostics.mjs", "auth-roles.mjs"):
        text = (audit_dir / script_name).read_text(encoding="utf-8")
        role_keys = extract_top_level_object_keys(
            text, "'/admin-api/system/permission/role/create'"
        )
        assert "status" not in role_keys, f"{script_name} 角色创建请求体残留多余字段 status"
        assert_keys_match_vo(f"{script_name}:role/create", role_keys, RoleSaveReqVO)

    # 2. 用户创建请求体
    auth_roles_text = (audit_dir / "auth-roles.mjs").read_text(encoding="utf-8")
    assert_keys_match_vo(
        "auth-roles.mjs:user/create",
        extract_top_level_object_keys(auth_roles_text, "'/admin-api/system/user/create'"),
        UserCreateReqVO,
    )
    final_contracts_text = (audit_dir / "final-contracts.mjs").read_text(encoding="utf-8")
    assert_keys_match_vo(
        "final-contracts.mjs:user/create",
        extract_top_level_object_keys(final_contracts_text, "'/admin-api/system/user/create'"),
        UserCreateReqVO,
    )

    # 3. 基础设施与渠道创建请求体
    remaining_text = (audit_dir / "remaining-actions.mjs").read_text(encoding="utf-8")
    assert_keys_match_vo(
        "remaining-actions.mjs:data-source/create",
        extract_top_level_object_keys(remaining_text, "'/admin-api/infra/data-source/create'"),
        DataSourceConfigSaveReqVO,
    )

    unattended_text = (audit_dir / "unattended-fixes.mjs").read_text(encoding="utf-8")
    assert_keys_match_vo(
        "unattended-fixes.mjs:mail/account/create",
        extract_top_level_object_keys(
            unattended_text, "endpoint: '/admin-api/system/mail/account'"
        ),
        MailAccountSaveReqVO,
    )
    assert_keys_match_vo(
        "unattended-fixes.mjs:sms/channel/create",
        extract_top_level_object_keys(unattended_text, "endpoint: '/admin-api/system/sms/channel'"),
        SmsChannelSaveReqVO,
    )
    assert_keys_match_vo(
        "unattended-fixes.mjs:social/client/create",
        extract_top_level_object_keys(
            unattended_text, "endpoint: '/admin-api/system/social/client'"
        ),
        SocialClientSaveReqVO,
    )
    assert_keys_match_vo(
        "unattended-fixes.mjs:codegen/create-list",
        extract_top_level_object_keys(unattended_text, "'/admin-api/infra/codegen/create-list'"),
        CodegenCreateListReqVO,
    )

    oauth_probes_text = (audit_dir / "oauth-probes.mjs").read_text(encoding="utf-8")
    assert_keys_match_vo(
        "oauth-probes.mjs:oauth2/client/create",
        extract_top_level_object_keys(
            oauth_probes_text, "'/admin-api/system/oauth2/client/create'"
        ),
        OAuth2ClientSaveReqVO,
    )

    # 4. 离线汇总后端所有真实 FastAPI 路由，核验全部走查脚本里的等待地址与方法。
    import importlib

    from fastapi import APIRouter
    from fastapi.routing import APIRoute

    backend_root = repo_root / "dushan-backend"
    backend_routes: set[tuple[str, str]] = set()
    for mod_dir, mod_seg in (
        ("module_system", "system"),
        ("module_infra", "infra"),
        ("module_member", "member"),
        ("module_crm", "crm"),
        ("module_im", "im"),
    ):
        for surface, surf_prefix in (("admin", "/admin-api"), ("app", "/app-api")):
            ctrl_root = backend_root / mod_dir / "controller" / surface
            if not ctrl_root.exists():
                continue
            for py_file in sorted(ctrl_root.rglob("*_controller.py")):
                mod_name = ".".join(py_file.relative_to(backend_root).with_suffix("").parts)
                mod = importlib.import_module(mod_name)
                for obj in vars(mod).values():
                    if not isinstance(obj, APIRouter):
                        continue
                    for route in obj.routes:
                        if not isinstance(route, APIRoute):
                            continue
                        raw_path = re.sub(r":[^}]+}", "}", route.path)
                        if raw_path.startswith(f"/{mod_seg}/") or raw_path == f"/{mod_seg}":
                            full_path = f"{surf_prefix}{raw_path}"
                        else:
                            full_path = f"{surf_prefix}/{mod_seg}{raw_path}"
                        for method in route.methods:
                            if method not in {"HEAD", "OPTIONS"}:
                                backend_routes.add((method.upper(), full_path))
    assert len(backend_routes) >= 340, f"离线发现的后端路由数异常偏少：{len(backend_routes)}"

    tools_root = repo_root / "dushan-test/tools"
    all_mjs = sorted(audit_dir.glob("*.mjs")) + [
        tools_root / "qr-login-browser.mjs",
        tools_root / "codegen-browser.mjs",
    ]
    checked_wait_pairs: list[tuple[str, str, str]] = []
    literal_wait_pat = re.compile(
        r"responseDuring\s*\(\s*['\"](/(?:admin-api|app-api)/[^'\"]+)['\"]\s*,\s*['\"]([A-Z]+)['\"]",
        re.S,
    )
    for script_path in all_mjs:
        src = script_path.read_text(encoding="utf-8")
        rel_name = script_path.relative_to(tools_root).as_posix()
        for match in literal_wait_pat.finditer(src):
            path_val, method_val = match.group(1), match.group(2)
            checked_wait_pairs.append((rel_name, method_val, path_val))
            assert (method_val, path_val) in backend_routes, (
                f"{rel_name} 中 responseDuring 等待地址与后端路由不匹配：{method_val} {path_val}"
            )

    # 覆盖模板化 responseDuring、waitForResponse、authData、page.on('request') 与 ui.create。
    explicit_wait_contracts: list[tuple[str, str, str]] = [
        ("accounts.mjs", "POST", "/admin-api/system/user/create"),
        ("accounts.mjs", "PUT", "/admin-api/system/user/update"),
        ("accounts.mjs", "POST", "/admin-api/system/mail/account/create"),
        ("accounts.mjs", "PUT", "/admin-api/system/mail/account/update"),
        ("accounts.mjs", "POST", "/admin-api/system/sms/channel/create"),
        ("accounts.mjs", "PUT", "/admin-api/system/sms/channel/update"),
        ("admin-crud.mjs", "POST", "/admin-api/system/permission/menu/create"),
        ("admin-crud.mjs", "PUT", "/admin-api/system/permission/menu/update"),
        ("admin-crud.mjs", "POST", "/admin-api/system/oauth2/client/create"),
        ("admin-crud.mjs", "PUT", "/admin-api/system/oauth2/client/update"),
        ("admin-crud.mjs", "POST", "/admin-api/system/social/client/create"),
        ("admin-crud.mjs", "PUT", "/admin-api/system/social/client/update"),
        ("auth-roles.mjs", "POST", "/admin-api/system/auth/login"),
        ("auth-roles.mjs", "GET", "/admin-api/system/user/page"),
        ("auth-roles.mjs", "PUT", "/admin-api/system/user/profile/update-password"),
        ("codegen-browser.mjs", "PUT", "/admin-api/infra/codegen/update"),
        ("codegen-browser.mjs", "PUT", "/admin-api/infra/codegen/sync-from-db"),
        ("content-crud.mjs", "POST", "/admin-api/system/dict/type/create"),
        ("content-crud.mjs", "PUT", "/admin-api/system/dict/type/update"),
        ("content-crud.mjs", "POST", "/admin-api/infra/config/type/create"),
        ("content-crud.mjs", "PUT", "/admin-api/infra/config/type/update"),
        ("content-crud.mjs", "POST", "/admin-api/system/mail/template/create"),
        ("content-crud.mjs", "PUT", "/admin-api/system/mail/template/update"),
        ("content-crud.mjs", "POST", "/admin-api/system/sms/template/create"),
        ("content-crud.mjs", "PUT", "/admin-api/system/sms/template/update"),
        ("content-crud.mjs", "POST", "/admin-api/system/announcement/create"),
        ("content-crud.mjs", "PUT", "/admin-api/system/announcement/update"),
        ("content-crud.mjs", "POST", "/admin-api/system/notification/create"),
        ("content-crud.mjs", "PUT", "/admin-api/system/notification/update"),
        ("content-operations.mjs", "POST", "/admin-api/system/dict/data/create"),
        ("content-operations.mjs", "POST", "/admin-api/infra/config/create"),
        ("content-operations.mjs", "POST", "/admin-api/system/announcement/create"),
        ("core-complete.mjs", "PUT", "/admin-api/system/dept/post/update-status"),
        ("core-complete.mjs", "PUT", "/admin-api/system/permission/role/update-status"),
        ("core-complete.mjs", "PUT", "/admin-api/system/dept/update-status"),
        ("core-crud.mjs", "POST", "/admin-api/system/dept/post/create"),
        ("core-crud.mjs", "PUT", "/admin-api/system/dept/post/update"),
        ("core-crud.mjs", "PUT", "/admin-api/system/dept/post/update-status"),
        ("core-crud.mjs", "POST", "/admin-api/system/permission/role/create"),
        ("core-crud.mjs", "PUT", "/admin-api/system/permission/role/update"),
        ("core-crud.mjs", "PUT", "/admin-api/system/permission/role/update-status"),
        ("core-crud.mjs", "POST", "/admin-api/system/dept/create"),
        ("core-crud.mjs", "PUT", "/admin-api/system/dept/update"),
        ("core-crud.mjs", "PUT", "/admin-api/system/dept/update-status"),
        ("infra-crud.mjs", "POST", "/admin-api/infra/data-source/create"),
        ("infra-crud.mjs", "PUT", "/admin-api/infra/data-source/update"),
        ("infra-crud.mjs", "POST", "/admin-api/infra/job/create"),
        ("infra-crud.mjs", "PUT", "/admin-api/infra/job/update"),
        ("infra-crud.mjs", "POST", "/admin-api/infra/mq/create"),
        ("infra-crud.mjs", "PUT", "/admin-api/infra/mq/update"),
        ("infra-crud.mjs", "POST", "/admin-api/infra/file/config/create"),
        ("infra-crud.mjs", "PUT", "/admin-api/infra/file/config/update"),
        ("primary-finish.mjs", "DELETE", "/admin-api/infra/cache/monitor/clear-cache-all"),
        ("qr-login-browser.mjs", "POST", "/admin-api/system/auth/login"),
        ("qr-login-browser.mjs", "POST", "/admin-api/system/auth/qr-login/consume"),
        ("qr-login-browser.mjs", "GET", "/admin-api/system/auth/get-permission-info"),
        ("remaining-actions.mjs", "POST", "/admin-api/infra/job/create"),
        ("remaining-actions.mjs", "PUT", "/admin-api/infra/job/update"),
        ("remaining-actions.mjs", "DELETE", "/admin-api/infra/job/delete-list"),
        ("remaining-actions.mjs", "POST", "/admin-api/infra/mq/create"),
        ("remaining-actions.mjs", "PUT", "/admin-api/infra/mq/update"),
        ("remaining-actions.mjs", "DELETE", "/admin-api/infra/mq/delete"),
        ("remaining-actions.mjs", "POST", "/admin-api/system/auth/qr-login/create"),
        ("remaining-actions.mjs", "POST", "/admin-api/system/auth/qr-login/poll"),
        ("run.mjs", "POST", "/admin-api/system/auth/login"),
        ("special-actions.mjs", "PUT", "/admin-api/infra/job/update-status"),
        ("unattended-fixes.mjs", "PUT", "/admin-api/system/dept/update"),
        ("unattended-fixes.mjs", "PUT", "/admin-api/system/mail/account/update"),
        ("unattended-fixes.mjs", "PUT", "/admin-api/system/sms/channel/update"),
        ("unattended-fixes.mjs", "PUT", "/admin-api/system/social/client/update"),
        ("unattended-fixes.mjs", "PUT", "/admin-api/system/oauth2/client/update"),
        ("utility-ui.mjs", "PUT", "/admin-api/infra/job/update-status"),
        ("websocket.mjs", "POST", "/admin-api/system/auth/refresh-token"),
    ]
    for label, method_val, path_val in explicit_wait_contracts:
        assert (method_val, path_val) in backend_routes, (
            f"{label} 等待地址不在后端路由中：{method_val} {path_val}"
        )
    assert len(checked_wait_pairs) >= 35

    # 5. 对照前端 OAuth2 图标上传真实链路，禁止走查等待地址滞留在旧 /infra/file/upload。
    fe_src = repo_root / "dushan-frontend/apps/web-ele/src"
    oauth_form_data = (fe_src / "views/system/oauth2/client/data.ts").read_text(encoding="utf-8")
    assert "createFilePorts('logo')" in oauth_form_data
    file_ports_src = (fe_src / "services/file/ports.ts").read_text(encoding="utf-8")
    assert "uploadBusinessFile(" in file_ports_src
    file_api_src = (fe_src / "api/infra/file/index.ts").read_text(encoding="utf-8")
    upload_fn_match = re.search(
        r"export async function uploadBusinessFile\b.*?requestClient\.upload<[^>]+>\(\s*['\"]([^'\"]+)['\"]",
        file_api_src,
        re.S,
    )
    assert upload_fn_match is not None, "未能从前端 file API 解析 uploadBusinessFile 路径"
    expected_business_upload = f"/admin-api{upload_fn_match.group(1)}"
    assert ("POST", expected_business_upload) in backend_routes

    oauth_case_start = unattended_text.index("OAuth 图标上传")
    oauth_case_block = unattended_text[oauth_case_start : oauth_case_start + 2500]
    oauth_upload_match = re.search(
        r"ui\.responseDuring\(\s*['\"]([^'\"]+)['\"]\s*,\s*['\"]([A-Z]+)['\"]\s*,\s*\(\)\s*=>\s*ui\.dialog\(\)\.locator\('input\[type=\"file\"\]'\)\.setInputFiles\(logo\)",
        oauth_case_block,
        re.S,
    )
    assert oauth_upload_match is not None, (
        "未在 OAuth 图标上传用例中找到文件上传 responseDuring 等待"
    )
    assert oauth_upload_match.group(1) == expected_business_upload, (
        f"OAuth 图标上传等待地址与前端现行接口不符：脚本={oauth_upload_match.group(1)}，"
        f"前端={expected_business_upload}"
    )
    assert oauth_upload_match.group(2) == "POST"

    # 6. final-contracts.mjs 自建的独立短信渠道与模板请求体也须严格对齐后端 VO。
    from module_system.controller.admin.sms.vo.template.sms_template_save_req_vo import (
        SmsTemplateSaveReqVO,
    )

    assert_keys_match_vo(
        "final-contracts.mjs:sms/channel/create",
        extract_top_level_object_keys(
            final_contracts_text, "'/admin-api/system/sms/channel/create'"
        ),
        SmsChannelSaveReqVO,
    )
    assert_keys_match_vo(
        "final-contracts.mjs:sms/template/create",
        extract_top_level_object_keys(
            final_contracts_text, "'/admin-api/system/sms/template/create'"
        ),
        SmsTemplateSaveReqVO,
    )
    assert "content-state.json" not in final_contracts_text, (
        "final-contracts.mjs 不应再依赖或消耗 content-state.json 中的短信模板"
    )


def test_ui_confirm_and_popconfirm_fail_without_visible_box_and_wait_for_close(tmp_path):
    """确认框与气泡确认框未出现时必须报错，禁止退化点击页面同名按钮，且点击后必须等待关闭。"""
    repo_root = Path(__file__).resolve().parents[2]
    ui_mjs = repo_root / "dushan-test/tools/frontend-audit/ui.mjs"
    node_exe = shutil.which("node")
    assert node_exe is not None, "测试需要 node 可执行文件"

    playwright_entry = os.environ.get("PLAYWRIGHT_ENTRY")
    if playwright_entry is None:
        candidate = (
            repo_root
            / "dushan-frontend/node_modules/.pnpm/playwright@1.60.0/node_modules/playwright/index.mjs"
        )
        if candidate.is_file():
            playwright_entry = str(candidate)
    if playwright_entry is None:
        pytest.skip("当前环境未安装本地 Playwright")

    probe_script = tmp_path / "probe-confirm.mjs"
    probe_script.write_text(
        """
import assert from 'node:assert/strict';
import { pathToFileURL } from 'node:url';

const playwright = await import(pathToFileURL(process.env.PLAYWRIGHT_ENTRY).href);
const { controls } = await import(pathToFileURL(process.env.UI_MJS).href);

const browser = await playwright.chromium.launch({
  channel: 'chrome',
  headless: true,
});
try {
  const page = await browser.newPage();
  await page.setContent(`<!doctype html>
<html>
  <body>
    <button type="button" id="decoy-ok">确定</button>
    <button type="button" id="decoy-confirm">确认</button>
    <div role="dialog" aria-label="普通表单弹窗">
      <button type="button" id="form-confirm">确认</button>
    </div>
    <div id="alert-box" role="alertdialog" aria-label="提示" style="display:none">
      <button type="button" id="alert-confirm">确认</button>
    </div>
    <div id="msg-box" class="el-message-box" style="display:none">
      <button type="button" id="msg-ok">确定</button>
    </div>
    <div id="stuck-alert" role="alertdialog" aria-label="卡住的提示" style="display:none">
      <button type="button" id="stuck-confirm">确认</button>
    </div>
    <div id="pop-box" class="el-popconfirm" style="display:none">
      <button type="button" id="pop-ok">确定</button>
    </div>
    <script>
      window.__clicks = {
        decoyOk: 0,
        decoyConfirm: 0,
        formConfirm: 0,
        alertConfirm: 0,
        msgOk: 0,
        stuckConfirm: 0,
        popOk: 0,
      };
      document.getElementById('decoy-ok').addEventListener('click', () => { window.__clicks.decoyOk += 1; });
      document.getElementById('decoy-confirm').addEventListener('click', () => { window.__clicks.decoyConfirm += 1; });
      document.getElementById('form-confirm').addEventListener('click', () => { window.__clicks.formConfirm += 1; });
      document.getElementById('alert-confirm').addEventListener('click', () => {
        window.__clicks.alertConfirm += 1;
        setTimeout(() => { document.getElementById('alert-box').style.display = 'none'; }, 80);
      });
      document.getElementById('msg-ok').addEventListener('click', () => {
        window.__clicks.msgOk += 1;
        setTimeout(() => { document.getElementById('msg-box').style.display = 'none'; }, 80);
      });
      document.getElementById('stuck-confirm').addEventListener('click', () => {
        window.__clicks.stuckConfirm += 1;
      });
      document.getElementById('pop-ok').addEventListener('click', () => {
        window.__clicks.popOk += 1;
        setTimeout(() => { document.getElementById('pop-box').style.display = 'none'; }, 80);
      });
    </script>
  </body>
</html>`);
  const ui = controls(page, assert);

  // 1. 页面存在同名按钮、普通 dialog 确认按钮与隐藏的 el-message-box 时，confirm() 必须失败且不得误点。
  await assert.rejects(
    () => ui.confirm({ timeout: 400 }),
    /期待出现可见的确认框/,
  );
  assert.deepEqual(await page.evaluate(() => window.__clicks), {
    decoyOk: 0,
    decoyConfirm: 0,
    formConfirm: 0,
    alertConfirm: 0,
    msgOk: 0,
    stuckConfirm: 0,
    popOk: 0,
  });

  // 2. alertdialog 可见时仅点击其内部按钮，且等到确认框关闭后才返回。
  await page.evaluate(() => {
    document.getElementById('alert-box').style.display = 'block';
  });
  await ui.confirm({ timeout: 2000 });
  assert.equal(await page.locator('#alert-box').isVisible(), false);
  assert.equal((await page.evaluate(() => window.__clicks)).alertConfirm, 1);
  assert.equal((await page.evaluate(() => window.__clicks)).decoyConfirm, 0);
  assert.equal((await page.evaluate(() => window.__clicks)).formConfirm, 0);

  // 3. Element Plus ElMessageBox（.el-message-box）可见时仅点击其内部按钮，且等到关闭后才返回。
  await page.evaluate(() => {
    document.getElementById('msg-box').style.display = 'block';
  });
  await ui.confirm({ timeout: 2000 });
  assert.equal(await page.locator('#msg-box').isVisible(), false);
  assert.equal((await page.evaluate(() => window.__clicks)).msgOk, 1);
  assert.equal((await page.evaluate(() => window.__clicks)).decoyOk, 0);

  // 4. 点击后确认框未关闭时必须报错。
  await page.evaluate(() => {
    document.getElementById('stuck-alert').style.display = 'block';
  });
  await assert.rejects(
    () => ui.confirm({ timeout: 400 }),
    /未关闭/,
  );
  assert.equal((await page.evaluate(() => window.__clicks)).stuckConfirm, 1);
  await page.evaluate(() => {
    document.getElementById('stuck-alert').style.display = 'none';
  });

  // 5. popconfirm 未出现时必须报错，出现时点击后必须等到关闭。
  await assert.rejects(
    () => ui.popconfirm({ timeout: 400 }),
    /期待出现可见的气泡确认框/,
  );
  assert.equal((await page.evaluate(() => window.__clicks)).decoyOk, 0);
  await page.evaluate(() => {
    document.getElementById('pop-box').style.display = 'block';
  });
  await ui.popconfirm({ timeout: 2000 });
  assert.equal(await page.locator('#pop-box').isVisible(), false);
  assert.equal((await page.evaluate(() => window.__clicks)).popOk, 1);
} finally {
  await browser.close();
}
""",
        encoding="utf-8",
    )

    env = dict(
        os.environ,
        PLAYWRIGHT_ENTRY=playwright_entry,
        UI_MJS=str(ui_mjs),
        TEMP=str(tmp_path),
        TMP=str(tmp_path),
        TMPDIR=str(tmp_path),
    )
    proc = subprocess.run(
        [node_exe, str(probe_script)],
        cwd=tmp_path,
        env=env,
        capture_output=True,
        text=True,
        encoding="utf-8",
        timeout=60,
    )
    assert proc.returncode == 0, proc.stdout + proc.stderr


def test_special_actions_job_pause_and_restore_waits_for_switch_and_fails_on_missing_confirm(
    tmp_path,
):
    """任务暂停与恢复必须等待开关就绪与全屏遮罩消失，逐次核验 update-status 请求；未弹出确认框时必须立即失败。"""
    import http.server
    import threading
    from urllib.parse import parse_qs, urlsplit

    repo_root = Path(__file__).resolve().parents[2]
    run_mjs = repo_root / "dushan-test/tools/frontend-audit/run.mjs"
    node_exe = shutil.which("node")
    assert node_exe is not None, "测试需要 node 可执行文件"

    playwright_entry = os.environ.get("PLAYWRIGHT_ENTRY")
    if playwright_entry is None:
        candidate = (
            repo_root
            / "dushan-frontend/node_modules/.pnpm/playwright@1.60.0/node_modules/playwright/index.mjs"
        )
        if candidate.is_file():
            playwright_entry = str(candidate)
    if playwright_entry is None:
        pytest.skip("当前环境未安装本地 Playwright")

    temp_root = tmp_path / "Temp"
    res_root = temp_root / "test-resources"
    work_dir = temp_root / "audit-job-toggle"
    for folder in (res_root, work_dir):
        folder.mkdir(parents=True)

    run_id = "run_job_toggle_01"
    audit_run_id = "audit_job_toggle_01"
    instance_token = "inst_job_toggle_01"
    redis_run_id = "redis_job_toggle_01"
    build_id = "build_job_toggle_01"
    admin_password = "JobToggleAdmin!1"

    manifest_path = res_root / "resources.json"
    manifest_path.write_text(
        json.dumps(
            {
                "schema_version": 2,
                "run_id": run_id,
                "resource_root": str(res_root),
                "mysql_port": 39931,
                "redis_port": 39932,
                "redis_run_id": redis_run_id,
                "allowed_redis_dbs": [0],
            }
        ),
        encoding="utf-8",
    )

    state = {
        "job_status": 1,
        "update_calls": [],
        "ignored_loading_clicks": 0,
        "swallow_second_confirm": False,
        "toggle_click_count": 0,
        "token_seq": 0,
    }

    def render_job_html() -> str:
        swallow_second = "true" if state["swallow_second_confirm"] else "false"
        return f"""<!doctype html>
<html>
  <head><meta charset="utf-8"><title>Job Toggle Stub</title></head>
  <body>
    <div id="app"></div>
    <section id="login-view" style="display:none">
      <input type="text" placeholder="请输入用户名" />
      <input type="password" placeholder="密码" />
      <button type="button" id="login-btn">login</button>
    </section>
    <main id="__vben_main_content" style="display:none">
      <button type="button" id="unrelated-confirm">确认</button>
      <table>
        <tbody>
          <tr rowid="10300000050001">
            <td>任务日志清理任务</td>
            <td>
              <div class="el-switch is-checked" id="job-switch">
                <input class="el-switch__input" type="checkbox" checked />
                <span class="el-switch__core"></span>
              </div>
            </td>
            <td>
              <button type="button" id="more-btn">更多</button>
            </td>
          </tr>
        </tbody>
      </table>
      <div id="more-menu" role="menu" style="display:none">
        <button type="button" role="menuitem" id="detail-item">详情</button>
      </div>
      <div id="detail-dialog" role="dialog" aria-label="任务详情" style="display:none">
        <button type="button" id="detail-close"><svg class="lucide-x"></svg></button>
        <p>infra.job.log.clean</p>
      </div>
      <div id="status-alert" role="alertdialog" aria-label="提示" style="display:none">
        <p id="status-alert-text"></p>
        <button type="button" id="status-confirm">确认</button>
      </div>
      <div id="fullscreen-mask" class="el-loading-mask is-fullscreen" style="display:none"></div>
    </main>
    <script>
      let memoryAccessToken = localStorage.getItem('stub_token') || 'job-admin-tok-seed';
      const route = {{ value: {{ path: '/' }} }};
      let currentStatus = {state["job_status"]};
      let pendingStatus = null;
      let switchLoading = false;
      let clickCount = 0;

      function syncRoute() {{
        const raw = window.location.hash.startsWith('#') ? window.location.hash.slice(1) : '/';
        route.value.path = raw || '/';
        const onAuth = route.value.path.startsWith('/auth/');
        document.getElementById('login-view').style.display = onAuth ? 'block' : 'none';
        document.getElementById('__vben_main_content').style.display = onAuth ? 'none' : 'block';
        if (!onAuth && memoryAccessToken) {{
          fetch('/admin-api/system/auth/get-permission-info', {{
            headers: {{ Authorization: 'Bearer ' + memoryAccessToken }}
          }});
        }}
      }}
      window.addEventListener('hashchange', syncRoute);
      syncRoute();
      document.getElementById('app').__vue_app__ = {{
        config: {{ globalProperties: {{ $router: {{ currentRoute: route }} }} }}
      }};

      document.getElementById('login-btn').addEventListener('click', async () => {{
        const username = document.querySelector('input[placeholder="请输入用户名"]').value;
        const password = document.querySelector('input[placeholder="密码"]').value;
        const res = await fetch('/admin-api/system/auth/login', {{
          method: 'POST',
          headers: {{ 'Content-Type': 'application/json' }},
          body: JSON.stringify({{ username, password }}),
        }});
        const body = await res.json();
        if (body.code === 0) {{
          memoryAccessToken = body.data.accessToken;
          localStorage.setItem('stub_token', memoryAccessToken);
          window.location.hash = '#/home';
          syncRoute();
        }}
      }});

      document.getElementById('more-btn').addEventListener('click', () => {{
        document.getElementById('more-menu').style.display = 'block';
      }});
      document.getElementById('detail-item').addEventListener('click', () => {{
        document.getElementById('more-menu').style.display = 'none';
        document.getElementById('detail-dialog').style.display = 'block';
      }});
      document.getElementById('detail-close').addEventListener('click', () => {{
        document.getElementById('detail-dialog').style.display = 'none';
      }});

      const sw = document.getElementById('job-switch');
      const swInput = sw.querySelector('input');
      const mask = document.getElementById('fullscreen-mask');
      function setLoading(flag) {{
        switchLoading = flag;
        sw.classList.toggle('is-disabled', flag);
        swInput.disabled = flag;
        if (flag) {{
          const spinner = document.createElement('span');
          spinner.className = 'is-loading';
          sw.appendChild(spinner);
          mask.style.display = 'block';
        }} else {{
          sw.querySelectorAll('.is-loading').forEach((node) => node.remove());
          mask.style.display = 'none';
        }}
      }}

      sw.addEventListener('click', () => {{
        if (switchLoading) {{
          fetch('/admin-api/__stub_ignored_click', {{ method: 'POST' }});
          return;
        }}
        clickCount += 1;
        if ({swallow_second} && clickCount === 2) {{
          return;
        }}
        pendingStatus = currentStatus === 1 ? 2 : 1;
        document.getElementById('status-alert-text').textContent =
          '确认将任务状态切换为 ' + pendingStatus + '？';
        document.getElementById('status-alert').style.display = 'block';
      }});

      document.getElementById('status-confirm').addEventListener('click', async () => {{
        document.getElementById('status-alert').style.display = 'none';
        setLoading(true);
        const resp = await fetch(
          '/admin-api/infra/job/update-status?id=10300000050001&status=' + pendingStatus,
          {{
            method: 'PUT',
            headers: {{ Authorization: 'Bearer ' + memoryAccessToken }},
          }},
        );
        const body = await resp.json();
        if (body.code === 0) {{
          currentStatus = pendingStatus;
          sw.classList.toggle('is-checked', currentStatus === 1);
          swInput.checked = currentStatus === 1;
        }}
        setTimeout(() => {{
          setLoading(false);
        }}, 350);
      }});
    </script>
  </body>
</html>"""

    binding_doc: dict[str, object] = {}

    class JobStubHandler(http.server.BaseHTTPRequestHandler):
        def log_message(self, fmt, *args):
            pass

        def _send_json(self, payload, status=200):
            raw = json.dumps(payload).encode("utf-8")
            self.send_response(status)
            self.send_header("Content-Type", "application/json; charset=utf-8")
            self.send_header("Content-Length", str(len(raw)))
            self.end_headers()
            self.wfile.write(raw)

        def do_GET(self):
            if self.path == "/openapi.json":
                self._send_json({"paths": {"/admin-api/system/auth/login": {"post": {}}}})
                return
            parsed = urlsplit(self.path)
            if parsed.path == "/admin-api/__test_binding":
                self._send_json(binding_doc)
                return
            if parsed.path == "/admin-api/system/auth/get-permission-info":
                self._send_json(
                    {
                        "code": 0,
                        "data": {
                            "user": {"id": "10100000010001", "username": "admin"},
                            "roles": ["super_admin"],
                            "permissions": ["*:*:*"],
                            "menus": [],
                        },
                    }
                )
                return
            if parsed.path == "/admin-api/infra/job/page":
                self._send_json(
                    {
                        "code": 0,
                        "data": {
                            "items": [
                                {
                                    "id": "10300000050001",
                                    "name": "任务日志清理任务",
                                    "handlerName": "infra.job.log.clean",
                                    "status": state["job_status"],
                                }
                            ],
                            "total": 1,
                        },
                    }
                )
                return
            if parsed.path == "/admin-api/infra/job/get":
                self._send_json(
                    {
                        "code": 0,
                        "data": {
                            "id": "10300000050001",
                            "name": "任务日志清理任务",
                            "handlerName": "infra.job.log.clean",
                            "status": state["job_status"],
                        },
                    }
                )
                return
            html = render_job_html().encode("utf-8")
            self.send_response(200)
            self.send_header("Content-Type", "text/html; charset=utf-8")
            self.send_header("Content-Length", str(len(html)))
            self.end_headers()
            self.wfile.write(html)

        def do_POST(self):
            import time

            parsed = urlsplit(self.path)
            length = int(self.headers.get("Content-Length", "0"))
            raw = self.rfile.read(length) if length > 0 else b""
            body = json.loads(raw.decode("utf-8")) if raw else {}
            if parsed.path == "/admin-api/__stub_ignored_click":
                state["ignored_loading_clicks"] += 1
                self._send_json({"code": 0, "data": True})
                return
            if parsed.path == "/admin-api/system/auth/login":
                if body.get("username") == "admin" and body.get("password") == admin_password:
                    state["token_seq"] += 1
                    self._send_json(
                        {
                            "code": 0,
                            "data": {
                                "userId": "10100000010001",
                                "accessToken": f"job-admin-tok-{state['token_seq']}",
                                "expiresTime": int((time.time() + 600) * 1000),
                            },
                        }
                    )
                    return
                self._send_json({"code": 401, "message": "口令错误"})
                return
            self._send_json({"code": 404, "message": f"unexpected POST {parsed.path}"}, 404)

        def do_PUT(self):
            parsed = urlsplit(self.path)
            query = parse_qs(parsed.query)
            if parsed.path == "/admin-api/infra/job/update-status":
                job_id = query["id"][0]
                next_status = int(query["status"][0])
                state["update_calls"].append((job_id, next_status))
                state["job_status"] = next_status
                self._send_json({"code": 0, "data": True})
                return
            self._send_json({"code": 404, "message": f"unexpected PUT {parsed.path}"}, 404)

    server = http.server.ThreadingHTTPServer(("127.0.0.1", 0), JobStubHandler)
    port = server.server_address[1]
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    try:
        origin = f"http://127.0.0.1:{port}"
        binding_doc.update(
            {
                "auditRunId": audit_run_id,
                "instanceToken": instance_token,
                "buildId": build_id,
                "basePath": "/",
                "resourceRunId": run_id,
                "resourceRoot": str(res_root),
                "origin": origin,
                "apiPort": port,
                "webPort": port,
                "database": "job_toggle_stub_db",
                "mysqlPort": 39931,
                "redisPort": 39932,
                "redisRunId": redis_run_id,
                "redisDb": 0,
                "lockHeld": True,
            }
        )
        server_doc = {
            **binding_doc,
            "resourceManifest": str(manifest_path),
            "workDir": str(work_dir),
            "adminPassword": admin_password,
        }
        (work_dir / "server.json").write_text(json.dumps(server_doc), encoding="utf-8")
        valid_meta = {
            "auditRunId": audit_run_id,
            "instanceToken": instance_token,
            "buildId": build_id,
            "origin": origin,
            "basePath": "/",
            "database": "job_toggle_stub_db",
        }
        for fname in ("core-state.json", "accounts-state.json", "infra-state.json"):
            (work_dir / fname).write_text(json.dumps({"_meta": valid_meta}), encoding="utf-8")

        base_env = dict(
            os.environ,
            DUSHAN_AUDIT_WORKDIR=str(work_dir),
            PLAYWRIGHT_ENTRY=playwright_entry,
            TEMP=str(tmp_path),
            TMP=str(tmp_path),
            TMPDIR=str(tmp_path),
        )
        for key in (
            "DUSHAN_AUDIT_SERVER",
            "DUSHAN_AUDIT_BROWSER",
            "DUSHAN_AUDIT_PROFILE",
            "DUSHAN_AUDIT_CASE_FILTER",
        ):
            base_env.pop(key, None)

        # 1. 正常场景：第一次切换后全屏遮罩与开关加载持续 350ms，脚本必须等待就绪后再做第二次切换。
        ok_proc = subprocess.run(
            [node_exe, str(run_mjs), "special-actions", "job-toggle-ok"],
            cwd=tmp_path,
            env={**base_env, "DUSHAN_AUDIT_CASE_FILTER": "^任务：详情、暂停和恢复$"},
            capture_output=True,
            text=True,
            encoding="utf-8",
            timeout=60,
        )
        assert ok_proc.returncode == 0, ok_proc.stdout + ok_proc.stderr
        assert state["update_calls"] == [
            ("10300000050001", 2),
            ("10300000050001", 1),
        ]
        assert state["ignored_loading_clicks"] == 0
        assert state["job_status"] == 1
        ok_results = json.loads(
            (work_dir / "browser/job-toggle-ok/results.json").read_text(encoding="utf-8")
        )
        assert len(ok_results) == 1
        assert ok_results[0]["status"] == "passed"

        # 2. 负例场景：第二次点击未弹出确认框（页面仍有无关“确认”按钮），必须直接在确认框等待处报错。
        state["job_status"] = 1
        state["update_calls"] = []
        state["swallow_second_confirm"] = True
        fail_proc = subprocess.run(
            [node_exe, str(run_mjs), "special-actions", "job-toggle-missing-confirm"],
            cwd=tmp_path,
            env={**base_env, "DUSHAN_AUDIT_CASE_FILTER": "^任务：详情、暂停和恢复$"},
            capture_output=True,
            text=True,
            encoding="utf-8",
            timeout=60,
        )
        assert fail_proc.returncode != 0
        fail_results = json.loads(
            (work_dir / "browser/job-toggle-missing-confirm/results.json").read_text(
                encoding="utf-8"
            )
        )
        assert len(fail_results) == 1
        assert fail_results[0]["status"] == "failed"
        assert fail_results[0]["error"] == "confirmation-missing"
        assert state["update_calls"] == [("10300000050001", 2)]
    finally:
        server.shutdown()
        server.server_close()


def test_user_import_fixtures_and_oauth_business_upload_self_sufficient(tmp_path):
    """用户导入夹具须从实时模板经 openpyxl 原子生成、OAuth 图标等待 business-upload，且缺省目录文件可自足补齐。"""
    import email.parser
    import email.policy
    import http.server
    import io
    import threading
    from types import SimpleNamespace
    from urllib.parse import parse_qs, urlsplit

    import openpyxl
    from pydantic import ValidationError

    from framework.common.enums import StatusEnum
    from framework.common.page.config.page_settings import PageSettings
    from framework.starter_excel.config.excel_settings import ExcelSettings
    from framework.starter_excel.public import ExcelReader, ExcelWriter
    from module_system.controller.admin.oauth2.vo.client.oauth2_client_save_req_vo import (
        OAuth2ClientSaveReqVO,
    )
    from module_system.controller.admin.oauth2.vo.client.oauth2_client_update_req_vo import (
        OAuth2ClientUpdateReqVO,
    )
    from module_system.controller.admin.user.vo.user.user_import_excel_vo import UserImportExcelVO
    from module_system.convert.user.user_convert import UserConvert
    from module_system.definitions.enums.common.common_sex_enum import CommonSexEnum

    repo_root = Path(__file__).resolve().parents[2]
    run_mjs = repo_root / "dushan-test/tools/frontend-audit/run.mjs"
    builder_py = repo_root / "dushan-test/tools/frontend-audit/build_user_import_xlsx.py"
    node_exe = shutil.which("node")
    assert node_exe is not None, "测试需要 node 可执行文件"

    playwright_entry = os.environ.get("PLAYWRIGHT_ENTRY")
    if playwright_entry is None:
        candidate = (
            repo_root
            / "dushan-frontend/node_modules/.pnpm/playwright@1.60.0/node_modules/playwright/index.mjs"
        )
        if candidate.is_file():
            playwright_entry = str(candidate)
    if playwright_entry is None:
        pytest.skip("当前环境未安装本地 Playwright")

    # 1. 校验生成器绝不手写表头：缺少必填表头列的模板必须直接报错。
    bad_template = tmp_path / "bad-template.xlsx"
    bad_wb = openpyxl.Workbook()
    bad_ws = bad_wb.active
    assert bad_ws is not None
    bad_ws.append(["用户昵称", "手机号码"])
    bad_wb.save(bad_template)
    bad_wb.close()
    bad_build = subprocess.run(
        [
            sys.executable,
            "-B",
            str(builder_py),
            "--out-dir",
            str(tmp_path / "bad-out"),
            "--import-username",
            "qaimp12345678",
            "--import-mobile",
            "15812345678",
            "--replacement-username",
            "qarep12345678",
            "--replacement-mobile",
            "15912345678",
        ],
        input=bad_template.read_bytes(),
        capture_output=True,
        timeout=30,
    )
    assert bad_build.returncode != 0
    assert "用户导入模板缺少预期表头列" in bad_build.stderr.decode("utf-8")

    # 2. 用后端真实 ExcelWriter 生成与现行接口一致的模板字节流。
    app_yaml = yaml.safe_load(
        (repo_root / "dushan-backend/application.yaml").read_text(encoding="utf-8")
    )
    excel_settings = ExcelSettings.model_validate(app_yaml["config"]["models"]["excel"])
    page_settings = PageSettings(
        default_size=20,
        max_size=100,
        fetch_all_enabled=True,
        fetch_all_max_rows=5000,
        max_sort_fields=5,
    )
    excel_writer = ExcelWriter(excel_settings, page_settings)
    excel_reader = ExcelReader(excel_settings)
    template_stream = asyncio.run(
        excel_writer.write(
            "用户列表",
            UserImportExcelVO,
            [
                UserImportExcelVO(
                    username="dushan1",
                    dept_id=None,
                    email="ds1@example.com",
                    mobile="15666666666",
                    nickname="渡山1",
                    status=StatusEnum.ENABLE.code,
                    sex=CommonSexEnum.FEMALE.code,
                ),
                UserImportExcelVO(
                    username="dushan2",
                    dept_id=None,
                    email="ds2@example.com",
                    mobile="15777777777",
                    nickname="渡山2",
                    status=StatusEnum.DISABLE.code,
                    sex=CommonSexEnum.MALE.code,
                ),
            ],
        )
    )
    template_bytes = template_stream.getvalue()
    template_stream.close()

    temp_root = tmp_path / "Temp"
    res_root = temp_root / "test-resources"
    work_dir = temp_root / "audit-self-sufficient"
    for folder in (res_root, work_dir):
        folder.mkdir(parents=True)

    run_id = "run_self_suff_01"
    audit_run_id = "audit_self_suff_01"
    instance_token = "inst_self_suff_01"
    redis_run_id = "redis_self_suff_01"
    build_id = "build_self_suff_01"
    admin_password = "SelfSuffAdmin!1"

    manifest_path = res_root / "resources.json"
    manifest_path.write_text(
        json.dumps(
            {
                "schema_version": 2,
                "run_id": run_id,
                "resource_root": str(res_root),
                "mysql_port": 39941,
                "redis_port": 39942,
                "redis_run_id": redis_run_id,
                "allowed_redis_dbs": [0],
            }
        ),
        encoding="utf-8",
    )

    state: dict[str, object] = {
        "imported_users": {},
        "oauth_clients": {},
        "oauth_counter": 900,
        "business_upload_calls": 0,
        "legacy_upload_calls": 0,
        "template_downloads": 0,
        "openapi_fetches": 0,
        "token_seq": 0,
    }

    def render_stub_html(origin: str) -> str:
        return """<!doctype html>
<html>
  <head><meta charset="utf-8"><title>Self Sufficient Audit Stub</title></head>
  <body>
    <div id="app"></div>
    <section id="login-view" style="display:none">
      <input type="text" placeholder="请输入用户名" />
      <input type="password" placeholder="密码" />
      <button type="button" id="login-btn">login</button>
    </section>
    <main id="__vben_main_content" style="display:none">
      <section id="view-users" style="display:none">
        <button type="button" id="open-import-btn">导入</button>
        <button type="button" id="open-export-btn">导出</button>
        <div role="dialog" id="export-dialog" style="display:none">
          <button type="button" id="download-export-btn">确认导出</button>
        </div>
      </section>
      <section id="view-oauth" style="display:none">
        <table><tbody id="oauth-tbody"></tbody></table>
      </section>
      <section id="view-generic" style="display:none">
        <h1>首页</h1>
      </section>
      <div id="import-dialog" role="dialog" aria-label="用户导入" style="display:none">
        <button type="button" id="import-close"><svg class="lucide-x"></svg></button>
        <input type="file" id="import-file-input" />
        <button type="button" id="download-tpl-btn">下载模板</button>
        <button type="button" id="confirm-import-btn">确认导入</button>
        <div id="import-summary"></div>
      </div>
      <div id="oauth-dialog" role="dialog" aria-label="修改 OAuth2 客户端" style="display:none">
        <button type="button" id="oauth-close"><svg class="lucide-x"></svg></button>
        <label>客户端名称<input type="text" id="oauth-name" /></label>
        <label>客户端密钥<input type="text" id="oauth-secret" value="" /></label>
        <div id="oauth-logo-box"></div>
        <button type="button" id="remove-logo-btn">移除</button>
        <input type="file" id="oauth-logo-input" />
        <button type="button" id="save-oauth-btn">确认</button>
      </div>
    </main>
    <script>
      let memoryAccessToken = localStorage.getItem('stub_token') || '';
      const route = { value: { path: '/' } };
      let editingOauthClient = null;
      let editingOauthLogo = '';

      function showOnly(id) {
        for (const el of document.querySelectorAll('main > section')) {
          el.style.display = el.id === id ? 'block' : 'none';
        }
      }

      async function renderOauthRows() {
        const res = await fetch('/admin-api/system/oauth2/client/page?page=1&pageSize=20', {
          headers: { Authorization: 'Bearer ' + memoryAccessToken },
        });
        const body = await res.json();
        const tbody = document.getElementById('oauth-tbody');
        tbody.innerHTML = '';
        for (const item of body.data.items) {
          const tr = document.createElement('tr');
          tr.setAttribute('rowid', item.id);
          const tdName = document.createElement('td');
          tdName.textContent = item.name;
          const tdAct = document.createElement('td');
          const btn = document.createElement('button');
          btn.type = 'button';
          btn.textContent = '修改';
          btn.addEventListener('click', async () => {
            const detailRes = await fetch('/admin-api/system/oauth2/client/get?id=' + item.id, {
              headers: { Authorization: 'Bearer ' + memoryAccessToken },
            });
            const detail = (await detailRes.json()).data;
            editingOauthClient = {
              id: detail.id,
              clientId: detail.clientId,
              status: detail.status,
              userType: detail.userType,
              accessTokenValiditySeconds: detail.accessTokenValiditySeconds,
              refreshTokenValiditySeconds: detail.refreshTokenValiditySeconds,
              redirectUris: detail.redirectUris,
              authorizedGrantTypes: detail.authorizedGrantTypes,
              scopes: detail.scopes,
              autoApproveScopes: detail.autoApproveScopes,
              authorities: detail.authorities,
              resourceIds: detail.resourceIds,
              credentialRevision: detail.credentialRevision,
            };
            editingOauthLogo = detail.logo;
            document.getElementById('oauth-name').value = detail.name;
            document.getElementById('oauth-secret').value = '';
            const box = document.getElementById('oauth-logo-box');
            box.innerHTML = '';
            if (detail.logo) {
              const img = document.createElement('img');
              img.setAttribute('src', detail.logo);
              box.appendChild(img);
            }
            document.getElementById('oauth-dialog').style.display = 'block';
          });
          tdAct.appendChild(btn);
          tr.appendChild(tdName);
          tr.appendChild(tdAct);
          tbody.appendChild(tr);
        }
      }

      async function syncRoute() {
        const raw = window.location.hash.startsWith('#') ? window.location.hash.slice(1) : '/auth/login';
        route.value.path = raw || '/auth/login';
        const onAuth = route.value.path.startsWith('/auth/');
        document.getElementById('login-view').style.display = onAuth ? 'block' : 'none';
        document.getElementById('__vben_main_content').style.display = onAuth ? 'none' : 'block';
        if (onAuth) return;
        if (memoryAccessToken) {
          fetch('/admin-api/system/auth/get-permission-info', {
            headers: { Authorization: 'Bearer ' + memoryAccessToken },
          });
        }
        if (route.value.path === '/system/user') {
          showOnly('view-users');
        } else if (route.value.path === '/system/oauth2/client') {
          showOnly('view-oauth');
          await renderOauthRows();
        } else {
          showOnly('view-generic');
        }
      }

      window.addEventListener('hashchange', syncRoute);
      syncRoute();
      document.getElementById('app').__vue_app__ = {
        config: { globalProperties: { $router: { currentRoute: route } } },
      };

      document.getElementById('login-btn').addEventListener('click', async () => {
        const username = document.querySelector('input[placeholder="请输入用户名"]').value;
        const password = document.querySelector('input[placeholder="密码"]').value;
        const res = await fetch('/admin-api/system/auth/login', {
          method: 'POST',
          headers: { 'Content-Type': 'application/json' },
          body: JSON.stringify({ username, password }),
        });
        const body = await res.json();
        if (body.code === 0) {
          memoryAccessToken = body.data.accessToken;
          localStorage.setItem('stub_token', memoryAccessToken);
          window.location.hash = '#/home';
        }
      });

      document.getElementById('open-export-btn').addEventListener('click', () => {
        document.getElementById('export-dialog').style.display = 'block';
      });
      document.getElementById('download-export-btn').addEventListener('click', async () => {
        const link = document.createElement('a');
        const response = await fetch('/admin-api/system/user/export-excel');
        link.href = URL.createObjectURL(await response.blob());
        link.download = 'users.xlsx';
        link.click();
        document.getElementById('export-dialog').style.display = 'none';
      });
      document.getElementById('open-import-btn').addEventListener('click', () => {
        document.getElementById('import-summary').textContent = '';
        document.getElementById('import-file-input').value = '';
        document.getElementById('import-dialog').style.display = 'block';
      });
      document.getElementById('import-close').addEventListener('click', () => {
        document.getElementById('import-dialog').style.display = 'none';
      });
      document.getElementById('download-tpl-btn').addEventListener('click', async () => {
        const link = document.createElement('a');
        const response = await fetch('/admin-api/system/user/get-import-template');
        link.href = URL.createObjectURL(await response.blob());
        link.download = '用户导入模板.xlsx';
        link.click();
      });
      document.getElementById('confirm-import-btn').addEventListener('click', async () => {
        const input = document.getElementById('import-file-input');
        const file = input.files && input.files[0];
        if (!file || !file.name.toLowerCase().endsWith('.xlsx')) {
          return;
        }
        const form = new FormData();
        form.append('file', file);
        form.append('updateSupport', 'false');
        const res = await fetch('/admin-api/system/user/import', {
          method: 'POST',
          headers: { Authorization: 'Bearer ' + memoryAccessToken },
          body: form,
        });
        const body = await res.json();
        if (body.code === 0) {
          const created = body.data.createUsernames.length;
          document.getElementById('import-summary').textContent = '新增 ' + created + ' 个';
        }
      });

      document.getElementById('oauth-close').addEventListener('click', () => {
        document.getElementById('oauth-dialog').style.display = 'none';
      });
      document.getElementById('remove-logo-btn').addEventListener('click', () => {
        editingOauthLogo = '';
        document.getElementById('oauth-logo-box').innerHTML = '';
      });
      document.getElementById('oauth-logo-input').addEventListener('change', async (ev) => {
        const file = ev.target.files && ev.target.files[0];
        if (!file) return;
        const form = new FormData();
        form.append('file', file);
        form.append('usage', 'logo');
        const res = await fetch('/admin-api/infra/file/business-upload', {
          method: 'POST',
          headers: { Authorization: 'Bearer ' + memoryAccessToken },
          body: form,
        });
        const body = await res.json();
        if (body.code === 0) {
          editingOauthLogo = body.data;
          const box = document.getElementById('oauth-logo-box');
          box.innerHTML = '';
          const img = document.createElement('img');
          img.setAttribute('src', editingOauthLogo);
          box.appendChild(img);
        }
      });
      document.getElementById('save-oauth-btn').addEventListener('click', async () => {
        const name = document.getElementById('oauth-name').value;
        const res = await fetch('/admin-api/system/oauth2/client/update', {
          method: 'PUT',
          headers: {
            Authorization: 'Bearer ' + memoryAccessToken,
            'Content-Type': 'application/json',
          },
          body: JSON.stringify({ ...editingOauthClient, name, logo: editingOauthLogo }),
        });
        const body = await res.json();
        if (body.code === 0) {
          document.getElementById('oauth-dialog').style.display = 'none';
          await renderOauthRows();
        }
      });
    </script>
  </body>
</html>"""

    binding_doc: dict[str, object] = {}
    origin_holder = [""]

    class SelfSufficientStubHandler(http.server.BaseHTTPRequestHandler):
        def log_message(self, fmt, *args):
            pass

        def _send_json(self, payload, status=200):
            raw = json.dumps(payload).encode("utf-8")
            self.send_response(status)
            self.send_header("Content-Type", "application/json; charset=utf-8")
            self.send_header("Content-Length", str(len(raw)))
            self.end_headers()
            self.wfile.write(raw)

        def _send_bytes(self, payload: bytes, content_type: str, disposition: str | None = None):
            self.send_response(200)
            self.send_header("Content-Type", content_type)
            if disposition is not None:
                self.send_header("Content-Disposition", disposition)
            self.send_header("Content-Length", str(len(payload)))
            self.end_headers()
            self.wfile.write(payload)

        def do_GET(self):
            parsed = urlsplit(self.path)
            query = parse_qs(parsed.query)
            if parsed.path == "/admin-api/__test_binding":
                self._send_json(binding_doc)
                return
            if parsed.path == "/openapi.json":
                state["openapi_fetches"] = int(state["openapi_fetches"]) + 1
                self._send_json(
                    {
                        "openapi": "3.1.0",
                        "paths": {
                            "/admin-api/system/auth/login": {
                                "post": {"x-route-access": {"mode": "public"}}
                            },
                            "/admin-api/system/oauth2/client/page": {
                                "get": {"x-route-access": {"mode": "protected"}}
                            },
                        },
                        "components": {"schemas": {}},
                    }
                )
                return
            if parsed.path == "/admin-api/system/auth/get-permission-info":
                self._send_json(
                    {
                        "code": 0,
                        "data": {
                            "user": {"id": "10100000010001", "username": "admin"},
                            "roles": ["super_admin"],
                            "permissions": ["system:user:export", "system:user:import"],
                            "menus": [
                                {
                                    "name": "用户管理",
                                    "path": "/system/user",
                                    "kind": "page",
                                    "component": "system/user/index",
                                }
                            ],
                        },
                    }
                )
                return
            if parsed.path == "/admin-api/system/user/export-excel":
                self._send_bytes(
                    template_bytes,
                    "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
                    'attachment; filename="users.xlsx"',
                )
                return
            if parsed.path == "/admin-api/system/user/get-import-template":
                state["template_downloads"] = int(state["template_downloads"]) + 1
                self._send_bytes(
                    template_bytes,
                    "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
                    'attachment; filename="user-import-template.xlsx"',
                )
                return
            if parsed.path == "/admin-api/system/oauth2/client/page":
                if "Authorization" not in self.headers:
                    self._send_json({"code": 1_004_001, "message": "未登录"})
                    return
                items = list(state["oauth_clients"].values())
                self._send_json({"code": 0, "data": {"items": items, "total": len(items)}})
                return
            if parsed.path == "/admin-api/system/oauth2/client/get":
                cid = query["id"][0]
                self._send_json({"code": 0, "data": state["oauth_clients"][cid]})
                return
            if parsed.path.startswith("/admin-api/infra/file/"):
                self._send_bytes(state["logo"], "image/png")
                return
            self._send_bytes(
                render_stub_html(origin_holder[0]).encode("utf-8"), "text/html; charset=utf-8"
            )

        def do_POST(self):
            import time

            parsed = urlsplit(self.path)
            length = int(self.headers["Content-Length"]) if "Content-Length" in self.headers else 0
            raw = self.rfile.read(length) if length > 0 else b""
            if parsed.path == "/admin-api/system/auth/login":
                body = json.loads(raw.decode("utf-8"))
                if body["username"] == "admin" and body["password"] == admin_password:
                    state["token_seq"] = int(state["token_seq"]) + 1
                    self._send_json(
                        {
                            "code": 0,
                            "data": {
                                "userId": "10100000010001",
                                "accessToken": f"self-suff-tok-{state['token_seq']}",
                                "expiresTime": int((time.time() + 600) * 1000),
                            },
                        }
                    )
                    return
                self._send_json({"code": 401, "message": "口令错误"})
                return
            if parsed.path == "/admin-api/infra/file/upload":
                state["legacy_upload_calls"] = int(state["legacy_upload_calls"]) + 1
                self._send_json({"code": 404, "message": "unexpected legacy upload"}, 404)
                return
            if parsed.path == "/admin-api/infra/file/business-upload":
                header = f"Content-Type: {self.headers['Content-Type']}\r\n\r\n".encode()
                form = email.parser.BytesParser(policy=email.policy.default).parsebytes(
                    header + raw
                )
                state["logo"] = next(
                    part.get_payload(decode=True)
                    for part in form.iter_parts()
                    if part.get_param("name", header="content-disposition") == "file"
                )
                state["business_upload_calls"] = int(state["business_upload_calls"]) + 1
                self._send_json(
                    {
                        "code": 0,
                        "data": f"{origin_holder[0]}/admin-api/infra/file/10300000040001/get/usage/logo/logo.png",
                    }
                )
                return
            if parsed.path == "/admin-api/system/oauth2/client/create":
                try:
                    create = OAuth2ClientSaveReqVO.model_validate_json(raw)
                except ValidationError:
                    self._send_json({"code": 422}, 422)
                    return
                state["oauth_counter"] = int(state["oauth_counter"]) + 1
                cid = str(state["oauth_counter"])
                state["oauth_clients"][cid] = {
                    **create.model_dump(
                        by_alias=True, exclude={"id", "secret"}, exclude_unset=True
                    ),
                    "id": cid,
                    "credentialRevision": 1,
                }
                self._send_json({"code": 0, "data": cid})
                return
            if parsed.path == "/admin-api/system/user/import":
                content_type = self.headers["Content-Type"]
                mime_header = f"Content-Type: {content_type}\r\nMIME-Version: 1.0\r\n\r\n".encode(
                    "utf-8"
                )
                msg = email.parser.BytesParser(policy=email.policy.default).parsebytes(
                    mime_header + raw
                )
                file_bytes: bytes | None = None
                file_name = "upload.xlsx"
                update_support = False
                for part in msg.iter_parts():
                    name = part.get_param("name", header="content-disposition")
                    if name == "file":
                        file_bytes = part.get_payload(decode=True)
                        part_filename = part.get_filename()
                        if part_filename:
                            file_name = part_filename
                    elif name == "updateSupport":
                        update_support = part.get_content().strip().lower() == "true"
                assert file_bytes is not None, "缺少 multipart file 字段"
                upload = SimpleNamespace(
                    filename=file_name,
                    content_type="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
                    file=io.BytesIO(file_bytes),
                )
                rows = asyncio.run(excel_reader.read(upload, UserImportExcelVO))
                created: list[str] = []
                updated: list[str] = []
                failures: dict[str, str] = {}
                imported_users = state["imported_users"]
                for row in rows:
                    vo = UserConvert.convert_import_to_create_vo(row, "ValidImportPass1!")
                    uname = vo.username
                    if uname in imported_users:
                        if update_support:
                            imported_users[uname] = vo.model_dump()
                            updated.append(uname)
                        else:
                            failures[uname] = "用户已存在"
                    else:
                        imported_users[uname] = vo.model_dump()
                        created.append(uname)
                self._send_json(
                    {
                        "code": 0,
                        "data": {
                            "createUsernames": created,
                            "updateUsernames": updated,
                            "failureUsernames": failures,
                        },
                    }
                )
                return
            self._send_json({"code": 404, "message": f"unexpected POST {parsed.path}"}, 404)

        def do_PUT(self):
            parsed = urlsplit(self.path)
            length = int(self.headers["Content-Length"]) if "Content-Length" in self.headers else 0
            raw = self.rfile.read(length) if length > 0 else b""
            if parsed.path == "/admin-api/system/oauth2/client/update":
                try:
                    update = OAuth2ClientUpdateReqVO.model_validate_json(raw)
                except ValidationError:
                    self._send_json({"code": 422}, 422)
                    return
                if "secret" in update.model_fields_set:
                    self._send_json({"code": 422}, 422)
                    return
                cid = str(update.id)
                if update.credential_revision != state["oauth_clients"][cid]["credentialRevision"]:
                    self._send_json({"code": 409}, 409)
                    return
                state["oauth_clients"][cid] = {
                    **update.model_dump(by_alias=True, exclude_unset=True),
                    "id": cid,
                    "credentialRevision": update.credential_revision + 1,
                }
                self._send_json({"code": 0, "data": True})
                return
            self._send_json({"code": 404, "message": f"unexpected PUT {parsed.path}"}, 404)

    server = http.server.ThreadingHTTPServer(("127.0.0.1", 0), SelfSufficientStubHandler)
    port = server.server_address[1]
    origin_holder[0] = f"http://127.0.0.1:{port}"
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    try:
        origin = origin_holder[0]
        binding_doc.update(
            {
                "auditRunId": audit_run_id,
                "instanceToken": instance_token,
                "buildId": build_id,
                "basePath": "/",
                "resourceRunId": run_id,
                "resourceRoot": str(res_root),
                "origin": origin,
                "apiPort": port,
                "webPort": port,
                "database": "self_suff_stub_db",
                "mysqlPort": 39941,
                "redisPort": 39942,
                "redisRunId": redis_run_id,
                "redisDb": 0,
                "lockHeld": True,
            }
        )
        server_doc = {
            **binding_doc,
            "pythonExecutable": sys.executable,
            "resourceManifest": str(manifest_path),
            "workDir": str(work_dir),
            "adminPassword": admin_password,
        }
        (work_dir / "server.json").write_text(json.dumps(server_doc), encoding="utf-8")

        base_env = dict(
            os.environ,
            DUSHAN_AUDIT_WORKDIR=str(work_dir),
            # 缩短 Windows 下的 Chrome 配置路径，确保各阶段重启后能读回 localStorage。
            DUSHAN_AUDIT_PROFILE="stub",
            PLAYWRIGHT_ENTRY=playwright_entry,
            TEMP=str(tmp_path),
            TMP=str(tmp_path),
            TMPDIR=str(tmp_path),
        )
        for key in (
            "DUSHAN_AUDIT_SERVER",
            "DUSHAN_AUDIT_BROWSER",
            "DUSHAN_AUDIT_CASE_FILTER",
        ):
            base_env.pop(key, None)

        # 3. 空白工作目录直接跑 unattended-fixes 的 F10 与 F11：无预置 xlsx、无预置 openapi.json。
        unattended_proc = subprocess.run(
            [node_exe, str(run_mjs), "unattended-fixes", "unattended-f10-f11"],
            cwd=tmp_path,
            env={**base_env, "DUSHAN_AUDIT_CASE_FILTER": "^(F10|F11)"},
            capture_output=True,
            text=True,
            encoding="utf-8",
            timeout=90,
        )
        assert unattended_proc.returncode == 0, unattended_proc.stdout + unattended_proc.stderr
        unattended_results = json.loads(
            (work_dir / "browser/unattended-f10-f11/results.json").read_text(encoding="utf-8")
        )
        assert len(unattended_results) == 2
        assert all(item["status"] == "passed" for item in unattended_results)
        assert state["business_upload_calls"] == 1
        assert state["legacy_upload_calls"] == 0
        (client,) = state["oauth_clients"].values()
        assert client["credentialRevision"] == 2
        assert "secret" not in client
        assert state["template_downloads"] >= 1
        assert len(state["imported_users"]) == 1
        assert not (work_dir / "user-import-template.xlsx").exists()
        for fname in (
            "user-import.xlsx",
            "user-import-replacement.xlsx",
            "user-import-update.xlsx",
        ):
            assert (work_dir / fname).is_file()
        assert not list(work_dir.glob("*.tmp*"))

        # 4. 接着跑 import-round2：复用同一生成器入口，按不同 scope 生成不冲突的新用户名完成新建/重复/更新。
        import_r2_proc = subprocess.run(
            [node_exe, str(run_mjs), "import-round2", "import-round2-standalone"],
            cwd=tmp_path,
            env=base_env,
            capture_output=True,
            text=True,
            encoding="utf-8",
            timeout=90,
        )
        assert import_r2_proc.returncode == 0, import_r2_proc.stdout + import_r2_proc.stderr
        r2_results = json.loads(
            (work_dir / "browser/import-round2-standalone/results.json").read_text(encoding="utf-8")
        )
        assert len(r2_results) == 3
        assert all(item["status"] == "passed" for item in r2_results)
        assert len(state["imported_users"]) == 2

        # 5. 删除 menus.json 与 page-inventory.json 后单跑 exports 与 auth-matrix，确认自足拉取并原子落盘。
        for fname in ("menus.json", "page-inventory.json", "openapi.json"):
            target = work_dir / fname
            if target.exists():
                target.unlink()
        exports_proc = subprocess.run(
            [node_exe, str(run_mjs), "exports", "exports-self-sufficient"],
            cwd=tmp_path,
            env=base_env,
            capture_output=True,
            text=True,
            encoding="utf-8",
            timeout=90,
        )
        assert exports_proc.returncode == 0, exports_proc.stdout + exports_proc.stderr
        assert (work_dir / "menus.json").is_file()
        assert (work_dir / "page-inventory.json").is_file()
        downloads = work_dir / "browser/exports-self-sufficient/downloads.json"
        assert len(json.loads(downloads.read_text(encoding="utf-8"))) == 1
        coverage = json.loads((downloads.parent / "export-coverage.json").read_text("utf-8"))
        assert coverage["verified"] == coverage["expected"] == coverage["templates"] == 1
        assert not list(downloads.parent.glob("*.xlsx"))
        results = json.loads((downloads.parent / "results.json").read_text(encoding="utf-8"))
        assert len(results) == 2 and results[-1]["name"] == "用户导入：下载 Excel 模板"

        matrix_proc = subprocess.run(
            [node_exe, str(run_mjs), "auth-matrix", "auth-matrix-self-sufficient"],
            cwd=tmp_path,
            env=base_env,
            capture_output=True,
            text=True,
            encoding="utf-8",
            timeout=90,
        )
        assert matrix_proc.returncode == 0, matrix_proc.stdout + matrix_proc.stderr
        matrix_dir = work_dir / "browser/auth-matrix-self-sufficient"
        summary = json.loads((matrix_dir / "phase-summary.json").read_text("utf-8"))
        assert summary["status"] == "passed"
        assert summary["anonymousCoverage"] == {
            "expected": 1,
            "selected": 1,
            "verified": 1,
            "filtered": False,
        }
        (denial,) = json.loads((matrix_dir / "anonymous-matrix.json").read_text("utf-8"))
        assert (denial["method"], denial["route"], denial["http"], denial["code"]) == (
            "GET",
            "/admin-api/system/oauth2/client/page",
            200,
            1_004_001,
        )
        spec = json.loads((work_dir / "openapi.json").read_text(encoding="utf-8"))
        assert set(spec) == {"_meta", "routeCount"} and spec["routeCount"] > 0
        assert int(state["openapi_fetches"]) >= 1
    finally:
        server.shutdown()
        server.server_close()


def test_delete_matrix_parent_child_order_and_reference_protections(tmp_path):
    """删除矩阵必须将全部有引用保护的子资源排在父资源之前，且拒绝非法顺序与缺漏。"""
    repo_root = Path(__file__).resolve().parents[2]
    delete_matrix_mjs = repo_root / "dushan-test/tools/frontend-audit/delete-matrix.mjs"
    node_exe = shutil.which("node")
    assert node_exe is not None, "测试需要 node 可执行文件"

    source = delete_matrix_mjs.read_text(encoding="utf-8")
    cases_anchor = source.index("const cases = [")
    cases_tail = source[cases_anchor : source.index("assert.deepEqual(", cases_anchor)]
    declared_case_keys = re.findall(r"key:\s*'([a-zA-Z0-9_]+)'", cases_tail)
    assert len(declared_case_keys) == 18

    required_pairs = [
        ("dictData", "dictType"),
        ("configData", "configType"),
        ("mailTemplate", "mailAccount"),
        ("smsTemplate", "smsChannel"),
        ("user", "dept"),
    ]
    for child_key, parent_key in required_pairs:
        assert child_key in declared_case_keys, f"删除矩阵缺少子资源 {child_key}"
        assert parent_key in declared_case_keys, f"删除矩阵缺少父资源 {parent_key}"
        assert declared_case_keys.index(child_key) < declared_case_keys.index(parent_key), (
            f"子资源 {child_key} 必须排在父资源 {parent_key} 之前"
        )

    probe_script = tmp_path / "probe-delete-order.mjs"
    probe_script.write_text(
        """
import assert from 'node:assert/strict';
import { pathToFileURL } from 'node:url';

const mod = await import(pathToFileURL(process.env.DELETE_MATRIX_MJS).href);
const { DELETE_MATRIX_ORDER, DELETE_MATRIX_PARENT_CHILD_PAIRS, validateDeleteMatrixOrder } = mod;

// 1. 当前声明顺序必须合法并通过校验。
validateDeleteMatrixOrder();
assert.ok(DELETE_MATRIX_ORDER.indexOf('smsTemplate') < DELETE_MATRIX_ORDER.indexOf('smsChannel'));
assert.ok(DELETE_MATRIX_ORDER.indexOf('mailTemplate') < DELETE_MATRIX_ORDER.indexOf('mailAccount'));
assert.ok(DELETE_MATRIX_ORDER.indexOf('dictData') < DELETE_MATRIX_ORDER.indexOf('dictType'));
assert.ok(DELETE_MATRIX_ORDER.indexOf('configData') < DELETE_MATRIX_ORDER.indexOf('configType'));
assert.ok(DELETE_MATRIX_ORDER.indexOf('user') < DELETE_MATRIX_ORDER.indexOf('dept'));

// 2. 缺失子资源必须报错。
const withoutSmsTemplate = DELETE_MATRIX_ORDER.filter((key) => key !== 'smsTemplate');
assert.throws(
  () => validateDeleteMatrixOrder(withoutSmsTemplate, DELETE_MATRIX_PARENT_CHILD_PAIRS),
  /缺少子资源 smsTemplate/,
);

// 3. 父资源排在子资源之前必须报错。
const inverted = [...DELETE_MATRIX_ORDER];
const tplIdx = inverted.indexOf('smsTemplate');
const chIdx = inverted.indexOf('smsChannel');
[inverted[tplIdx], inverted[chIdx]] = [inverted[chIdx], inverted[tplIdx]];
assert.throws(
  () => validateDeleteMatrixOrder(inverted, DELETE_MATRIX_PARENT_CHILD_PAIRS),
  /父子顺序非法/,
);
""",
        encoding="utf-8",
    )
    proc = subprocess.run(
        [node_exe, str(probe_script)],
        cwd=tmp_path,
        env=dict(os.environ, DELETE_MATRIX_MJS=str(delete_matrix_mjs)),
        capture_output=True,
        text=True,
        encoding="utf-8",
        timeout=30,
    )
    assert proc.returncode == 0, proc.stdout + proc.stderr


def test_delete_matrix_deletes_sms_template_before_sms_channel(tmp_path):
    """带引用保护的离线替身下，delete-matrix 必须先删除短信模板再删除短信渠道，且拒绝删除默认数据源。"""
    import http.server
    import threading
    from urllib.parse import parse_qs, urlsplit

    from pydantic import ValidationError

    from module_system.controller.admin.sms.vo.channel.sms_channel_save_req_vo import (
        SmsChannelSaveReqVO,
    )
    from module_system.controller.admin.sms.vo.template.sms_template_save_req_vo import (
        SmsTemplateSaveReqVO,
    )

    repo_root = Path(__file__).resolve().parents[2]
    run_mjs = repo_root / "dushan-test/tools/frontend-audit/run.mjs"
    node_exe = shutil.which("node")
    assert node_exe is not None, "测试需要 node 可执行文件"

    playwright_entry = os.environ.get("PLAYWRIGHT_ENTRY")
    if playwright_entry is None:
        candidate = (
            repo_root
            / "dushan-frontend/node_modules/.pnpm/playwright@1.60.0/node_modules/playwright/index.mjs"
        )
        if candidate.is_file():
            playwright_entry = str(candidate)
    if playwright_entry is None:
        pytest.skip("当前环境未安装本地 Playwright")

    temp_root = tmp_path / "Temp"
    res_root = temp_root / "test-resources"
    work_dir = temp_root / "audit-delete-order"
    for folder in (res_root, work_dir):
        folder.mkdir(parents=True)

    run_id = "run_del_order_01"
    audit_run_id = "audit_del_order_01"
    instance_token = "inst_del_order_01"
    redis_run_id = "redis_del_order_01"
    build_id = "build_del_order_01"
    admin_password = "DelOrderAdmin!1"

    manifest_path = res_root / "resources.json"
    manifest_path.write_text(
        json.dumps(
            {
                "schema_version": 2,
                "run_id": run_id,
                "resource_root": str(res_root),
                "mysql_port": 39951,
                "redis_port": 39952,
                "redis_run_id": redis_run_id,
                "allowed_redis_dbs": [0],
            }
        ),
        encoding="utf-8",
    )

    state: dict[str, object] = {
        "channels": {
            "7001": {
                "id": "7001",
                "signature": "QA短信渠道",
                "code": "ALIYUN",
                "status": 1,
                "apiKey": "qa-key",
                "apiSecret": "qa-secret",
                "remark": "独立测试渠道",
            }
        },
        "templates": {
            "8001": {
                "id": "8001",
                "type": 1,
                "builtin": 2,
                "status": 1,
                "code": "qa_sms_tpl",
                "name": "QA短信模板",
                "content": "测试 {code}",
                "apiTemplateId": "QA_TEMPLATE",
                "channelId": "7001",
                "channelCode": "ALIYUN",
            }
        },
        "next_id": 9000,
        "delete_events": [],
        "ref_guard_hits": 0,
    }

    stub_html = """<!doctype html>
<html>
  <head><meta charset="utf-8"><title>Delete Order Stub</title></head>
  <body>
    <div id="app"></div>
    <main id="__vben_main_content">
      <section id="view-sms-template" style="display:none">
        <button type="button" id="tpl-batch-del">批量删除</button>
        <table><tbody id="tpl-tbody"></tbody></table>
      </section>
      <section id="view-sms-channel" style="display:none">
        <button type="button" id="ch-batch-del">批量删除</button>
        <table><tbody id="ch-tbody"></tbody></table>
      </section>
      <div id="status-alert" role="alertdialog" aria-label="提示" style="display:none">
        <button type="button" id="status-confirm">确认</button>
      </div>
      <div id="del-pop" class="el-popconfirm" style="display:none">
        <button type="button" id="del-pop-ok">确定</button>
      </div>
    </main>
    <script>
      const token = 'del-order-admin-tok';
      const route = { value: { path: '/' } };
      let pendingStatusAction = null;
      let pendingPopAction = null;
      let checkedTplIds = new Set();
      let checkedChIds = new Set();

      async function renderList(kind) {
        const isTpl = kind === 'template';
        const url = isTpl ? '/admin-api/system/sms/template/page' : '/admin-api/system/sms/channel/page';
        const res = await fetch(url, { headers: { Authorization: 'Bearer ' + token } });
        const items = (await res.json()).data.items;
        const tbody = document.getElementById(isTpl ? 'tpl-tbody' : 'ch-tbody');
        const checkedSet = isTpl ? checkedTplIds : checkedChIds;
        checkedSet.clear();
        tbody.innerHTML = '';
        for (const item of items) {
          const tr = document.createElement('tr');
          tr.setAttribute('rowid', item.id);
          const tdCheck = document.createElement('td');
          const cb = document.createElement('span');
          cb.className = 'vxe-cell--checkbox';
          cb.textContent = '[ ]';
          cb.addEventListener('click', () => {
            if (checkedSet.has(item.id)) checkedSet.delete(item.id);
            else checkedSet.add(item.id);
          });
          tdCheck.appendChild(cb);

          const tdSwitch = document.createElement('td');
          const sw = document.createElement('div');
          sw.className = 'el-switch' + (item.status === 1 ? ' is-checked' : '');
          const swInput = document.createElement('input');
          swInput.type = 'checkbox';
          swInput.checked = item.status === 1;
          sw.appendChild(swInput);
          sw.addEventListener('click', () => {
            const nextStatus = item.status === 1 ? 0 : 1;
            pendingStatusAction = async () => {
              const ep = isTpl
                ? '/admin-api/system/sms/template/update-status'
                : '/admin-api/system/sms/channel/update-status';
              await fetch(ep + '?id=' + item.id + '&status=' + nextStatus, {
                method: 'PUT',
                headers: { Authorization: 'Bearer ' + token },
              });
              item.status = nextStatus;
              sw.classList.toggle('is-checked', nextStatus === 1);
              swInput.checked = nextStatus === 1;
            };
            document.getElementById('status-alert').style.display = 'block';
          });
          tdSwitch.appendChild(sw);

          const tdAct = document.createElement('td');
          const delBtn = document.createElement('button');
          delBtn.type = 'button';
          delBtn.textContent = '删除';
          delBtn.addEventListener('click', () => {
            pendingPopAction = async () => {
              const ep = isTpl
                ? '/admin-api/system/sms/template/delete?id=' + item.id
                : '/admin-api/system/sms/channel/delete?id=' + item.id;
              const resp = await fetch(ep, {
                method: 'DELETE',
                headers: { Authorization: 'Bearer ' + token },
              });
              const body = await resp.json();
              if (body.code === 0) tr.remove();
            };
            document.getElementById('del-pop').style.display = 'block';
          });
          tdAct.appendChild(delBtn);

          tr.appendChild(tdCheck);
          tr.appendChild(tdSwitch);
          tr.appendChild(tdAct);
          tbody.appendChild(tr);
        }
      }

      document.getElementById('tpl-batch-del').addEventListener('click', () => {
        pendingPopAction = async () => {
          const qs = [...checkedTplIds].map((id) => 'ids=' + id).join('&');
          const resp = await fetch('/admin-api/system/sms/template/delete-list?' + qs, {
            method: 'DELETE',
            headers: { Authorization: 'Bearer ' + token },
          });
          const body = await resp.json();
          if (body.code === 0) await renderList('template');
        };
        document.getElementById('del-pop').style.display = 'block';
      });

      document.getElementById('ch-batch-del').addEventListener('click', () => {
        pendingPopAction = async () => {
          const qs = [...checkedChIds].map((id) => 'ids=' + id).join('&');
          const resp = await fetch('/admin-api/system/sms/channel/delete-list?' + qs, {
            method: 'DELETE',
            headers: { Authorization: 'Bearer ' + token },
          });
          const body = await resp.json();
          if (body.code === 0) await renderList('channel');
        };
        document.getElementById('del-pop').style.display = 'block';
      });

      document.getElementById('status-confirm').addEventListener('click', async () => {
        document.getElementById('status-alert').style.display = 'none';
        if (pendingStatusAction) {
          const fn = pendingStatusAction;
          pendingStatusAction = null;
          await fn();
        }
      });

      document.getElementById('del-pop-ok').addEventListener('click', async () => {
        document.getElementById('del-pop').style.display = 'none';
        if (pendingPopAction) {
          const fn = pendingPopAction;
          pendingPopAction = null;
          await fn();
        }
      });

      async function syncRoute() {
        const raw = window.location.hash.startsWith('#') ? window.location.hash.slice(1) : '/';
        route.value.path = raw || '/';
        fetch('/admin-api/system/auth/get-permission-info', {
          headers: { Authorization: 'Bearer ' + token },
        });
        document.getElementById('view-sms-template').style.display =
          route.value.path === '/system/message/sms/template' ? 'block' : 'none';
        document.getElementById('view-sms-channel').style.display =
          route.value.path === '/system/message/sms/channel' ? 'block' : 'none';
        if (route.value.path === '/system/message/sms/template') {
          await renderList('template');
        } else if (route.value.path === '/system/message/sms/channel') {
          await renderList('channel');
        }
      }
      window.addEventListener('hashchange', syncRoute);
      syncRoute();
      document.getElementById('app').__vue_app__ = {
        config: { globalProperties: { $router: { currentRoute: route } } },
      };
    </script>
  </body>
</html>"""

    binding_doc: dict[str, object] = {}

    class DeleteOrderStubHandler(http.server.BaseHTTPRequestHandler):
        def log_message(self, fmt, *args):
            pass

        def _send_json(self, payload, status=200):
            raw = json.dumps(payload).encode("utf-8")
            self.send_response(status)
            self.send_header("Content-Type", "application/json; charset=utf-8")
            self.send_header("Content-Length", str(len(raw)))
            self.end_headers()
            self.wfile.write(raw)

        def do_GET(self):
            if self.path == "/openapi.json":
                self._send_json(
                    {
                        "paths": {
                            "/admin-api/system/sms/template/create": {
                                "post": {
                                    "requestBody": {
                                        "content": {
                                            "application/json": {
                                                "schema": {
                                                    "$ref": "#/components/schemas/SmsTemplateSaveReqVO"
                                                }
                                            }
                                        }
                                    }
                                }
                            },
                            "/admin-api/system/sms/template/update-status": {"put": {}},
                            "/admin-api/system/sms/template/delete": {"delete": {}},
                            "/admin-api/system/sms/template/delete-list": {"delete": {}},
                            "/admin-api/system/sms/channel/create": {
                                "post": {
                                    "requestBody": {
                                        "content": {
                                            "application/json": {
                                                "schema": {
                                                    "$ref": "#/components/schemas/SmsChannelSaveReqVO"
                                                }
                                            }
                                        }
                                    }
                                }
                            },
                            "/admin-api/system/sms/channel/update-status": {"put": {}},
                            "/admin-api/system/sms/channel/delete": {"delete": {}},
                            "/admin-api/system/sms/channel/delete-list": {"delete": {}},
                        },
                        "components": {
                            "schemas": {
                                "SmsTemplateSaveReqVO": SmsTemplateSaveReqVO.model_json_schema(
                                    by_alias=True
                                ),
                                "SmsChannelSaveReqVO": SmsChannelSaveReqVO.model_json_schema(
                                    by_alias=True
                                ),
                            }
                        },
                    }
                )
                return
            parsed = urlsplit(self.path)
            query = parse_qs(parsed.query)
            if parsed.path == "/admin-api/__test_binding":
                self._send_json(binding_doc)
                return
            if parsed.path == "/admin-api/system/auth/get-permission-info":
                self._send_json(
                    {
                        "code": 0,
                        "data": {
                            "user": {"id": "10100000010001", "username": "admin"},
                            "roles": ["super_admin"],
                            "permissions": ["*:*:*"],
                            "menus": [],
                        },
                    }
                )
                return
            if parsed.path == "/admin-api/system/sms/template/page":
                items = list(state["templates"].values())
                self._send_json({"code": 0, "data": {"items": items, "total": len(items)}})
                return
            if parsed.path == "/admin-api/system/sms/template/get":
                tid = query["id"][0]
                self._send_json({"code": 0, "data": state["templates"][tid]})
                return
            if parsed.path == "/admin-api/system/sms/channel/page":
                items = list(state["channels"].values())
                self._send_json({"code": 0, "data": {"items": items, "total": len(items)}})
                return
            if parsed.path == "/admin-api/system/sms/channel/get":
                cid = query["id"][0]
                self._send_json({"code": 0, "data": state["channels"][cid]})
                return
            raw = stub_html.encode("utf-8")
            self.send_response(200)
            self.send_header("Content-Type", "text/html; charset=utf-8")
            self.send_header("Content-Length", str(len(raw)))
            self.end_headers()
            self.wfile.write(raw)

        def do_POST(self):
            parsed = urlsplit(self.path)
            length = int(self.headers["Content-Length"]) if "Content-Length" in self.headers else 0
            raw = self.rfile.read(length) if length > 0 else b""
            body = json.loads(raw.decode("utf-8")) if raw else {}
            if parsed.path == "/admin-api/system/sms/template/create":
                try:
                    SmsTemplateSaveReqVO.model_validate(body)
                except ValidationError:
                    self._send_json({"code": 422, "message": "Invalid request parameters"})
                    return
                if body["channelId"] not in state["channels"]:
                    self._send_json({"code": 1_002_011_001, "message": "短信渠道不存在"})
                    return
                state["next_id"] = int(state["next_id"]) + 1
                new_id = str(state["next_id"])
                state["templates"][new_id] = {"id": new_id, "builtin": 2, **body}
                self._send_json({"code": 0, "data": new_id})
                return
            if parsed.path == "/admin-api/system/sms/channel/create":
                try:
                    SmsChannelSaveReqVO.model_validate(body)
                except ValidationError:
                    self._send_json({"code": 422, "message": "Invalid request parameters"})
                    return
                state["next_id"] = int(state["next_id"]) + 1
                new_id = str(state["next_id"])
                state["channels"][new_id] = {"id": new_id, **body}
                self._send_json({"code": 0, "data": new_id})
                return
            self._send_json({"code": 404, "message": f"unexpected POST {parsed.path}"}, 404)

        def do_PUT(self):
            parsed = urlsplit(self.path)
            query = parse_qs(parsed.query)
            if parsed.path == "/admin-api/system/sms/template/update-status":
                tid = query["id"][0]
                state["templates"][tid]["status"] = int(query["status"][0])
                self._send_json({"code": 0, "data": True})
                return
            if parsed.path == "/admin-api/system/sms/channel/update-status":
                cid = query["id"][0]
                state["channels"][cid]["status"] = int(query["status"][0])
                self._send_json({"code": 0, "data": True})
                return
            self._send_json({"code": 404, "message": f"unexpected PUT {parsed.path}"}, 404)

        def do_DELETE(self):
            parsed = urlsplit(self.path)
            query = parse_qs(parsed.query)
            if parsed.path == "/admin-api/system/sms/template/delete":
                tid = query["id"][0]
                state["templates"].pop(tid)
                state["delete_events"].append(("smsTemplate:delete", tid))
                self._send_json({"code": 0, "data": True})
                return
            if parsed.path == "/admin-api/system/sms/template/delete-list":
                for tid in query["ids"]:
                    state["templates"].pop(tid)
                    state["delete_events"].append(("smsTemplate:delete-list", tid))
                self._send_json({"code": 0, "data": len(query["ids"])})
                return
            if parsed.path == "/admin-api/system/sms/channel/delete":
                cid = query["id"][0]
                if any(tpl["channelId"] == cid for tpl in state["templates"].values()):
                    state["ref_guard_hits"] = int(state["ref_guard_hits"]) + 1
                    self._send_json(
                        {"code": 1_002_011_002, "message": "无法删除，该短信渠道还有短信模板"}
                    )
                    return
                state["channels"].pop(cid)
                state["delete_events"].append(("smsChannel:delete", cid))
                self._send_json({"code": 0, "data": True})
                return
            if parsed.path == "/admin-api/system/sms/channel/delete-list":
                for cid in query["ids"]:
                    if any(tpl["channelId"] == cid for tpl in state["templates"].values()):
                        state["ref_guard_hits"] = int(state["ref_guard_hits"]) + 1
                        self._send_json(
                            {"code": 1_002_011_002, "message": "无法删除，该短信渠道还有短信模板"}
                        )
                        return
                for cid in query["ids"]:
                    state["channels"].pop(cid)
                    state["delete_events"].append(("smsChannel:delete-list", cid))
                self._send_json({"code": 0, "data": len(query["ids"])})
                return
            self._send_json({"code": 404, "message": f"unexpected DELETE {parsed.path}"}, 404)

    server = http.server.ThreadingHTTPServer(("127.0.0.1", 0), DeleteOrderStubHandler)
    port = server.server_address[1]
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    try:
        origin = f"http://127.0.0.1:{port}"
        binding_doc.update(
            {
                "auditRunId": audit_run_id,
                "instanceToken": instance_token,
                "buildId": build_id,
                "basePath": "/",
                "resourceRunId": run_id,
                "resourceRoot": str(res_root),
                "origin": origin,
                "apiPort": port,
                "webPort": port,
                "database": "del_order_stub_db",
                "mysqlPort": 39951,
                "redisPort": 39952,
                "redisRunId": redis_run_id,
                "redisDb": 0,
                "lockHeld": True,
            }
        )
        server_doc = {
            **binding_doc,
            "pythonExecutable": sys.executable,
            "resourceManifest": str(manifest_path),
            "workDir": str(work_dir),
            "adminPassword": admin_password,
        }
        (work_dir / "server.json").write_text(json.dumps(server_doc), encoding="utf-8")
        valid_meta = {
            "auditRunId": audit_run_id,
            "instanceToken": instance_token,
            "buildId": build_id,
            "origin": origin,
            "basePath": "/",
            "database": "del_order_stub_db",
        }
        for fname, payload in (
            ("core-state.json", {"_meta": valid_meta}),
            (
                "accounts-state.json",
                {
                    "_meta": valid_meta,
                    "smsChannel": {"id": "7001", "record": state["channels"]["7001"]},
                },
            ),
            (
                "content-state.json",
                {
                    "_meta": valid_meta,
                    "smsTemplate": {"id": "8001", "record": state["templates"]["8001"]},
                },
            ),
            ("admin-state.json", {"_meta": valid_meta}),
            (
                "infra-state.json",
                {
                    "_meta": valid_meta,
                    "dataSource": {
                        "id": "501",
                        "record": {"id": "501", "name": "默认主库", "isDefault": True},
                    },
                },
            ),
        ):
            (work_dir / fname).write_text(json.dumps(payload), encoding="utf-8")

        base_env = dict(
            os.environ,
            DUSHAN_AUDIT_WORKDIR=str(work_dir),
            PLAYWRIGHT_ENTRY=playwright_entry,
            TEMP=str(tmp_path),
            TMP=str(tmp_path),
            TMPDIR=str(tmp_path),
        )
        for key in (
            "DUSHAN_AUDIT_SERVER",
            "DUSHAN_AUDIT_BROWSER",
            "DUSHAN_AUDIT_PROFILE",
            "DUSHAN_AUDIT_CASE_FILTER",
        ):
            base_env.pop(key, None)

        # 1. 同时执行短信模板与短信渠道删除矩阵：必须先删模板再删渠道，零引用保护报错。
        proc = subprocess.run(
            [node_exe, str(run_mjs), "delete-matrix", "sms-child-before-parent"],
            cwd=tmp_path,
            env={**base_env, "DUSHAN_AUDIT_CASE_FILTER": "^(短信模板|短信渠道)："},
            capture_output=True,
            text=True,
            encoding="utf-8",
            timeout=90,
        )
        assert proc.returncode == 0, proc.stdout + proc.stderr
        results = json.loads(
            (work_dir / "browser/sms-child-before-parent/results.json").read_text(encoding="utf-8")
        )
        assert len(results) == 8
        assert all(item["status"] == "passed" for item in results)
        assert state["ref_guard_hits"] == 0
        assert state["templates"] == {}
        assert state["channels"] == {}
        events = state["delete_events"]
        assert len(events) == 4
        assert events[0] == ("smsTemplate:delete", "8001")
        assert events[1][0] == "smsTemplate:delete-list"
        assert events[2] == ("smsChannel:delete", "7001")
        assert events[3][0] == "smsChannel:delete-list"

        # 2. 保护性前置拦截：若 infra-state.json 指向默认数据源（isDefault=true），删除前必须直接拒绝。
        blocked_proc = subprocess.run(
            [node_exe, str(run_mjs), "delete-matrix", "default-ds-blocked"],
            cwd=tmp_path,
            env={**base_env, "DUSHAN_AUDIT_CASE_FILTER": "^数据源："},
            capture_output=True,
            text=True,
            encoding="utf-8",
            timeout=60,
        )
        assert blocked_proc.returncode != 0
        assert "protected-data-source" in blocked_proc.stderr
    finally:
        server.shutdown()
        server.server_close()


def test_auth_revoked_recovery_requires_successful_refresh_and_retry(
    tmp_path, audit_session_bundle
):
    """验证浏览器撤销凭据后，只有续期并携新凭据重放原请求才算恢复。"""
    import http.server
    import threading
    from urllib.parse import urlsplit

    repo_root = Path(__file__).resolve().parents[2]
    run_mjs = repo_root / "dushan-test/tools/frontend-audit/run.mjs"
    node_exe = shutil.which("node")
    assert node_exe is not None, "测试需要 node 可执行文件"

    playwright_entry, client_bundle = audit_session_bundle

    temp_root = tmp_path / "Temp"
    res_root = temp_root / "test-resources"
    work_dir = temp_root / "audit-recovery"
    for folder in (res_root, work_dir):
        folder.mkdir(parents=True)

    run_id = "run_recovery_01"
    audit_run_id = "audit_recovery_01"
    instance_token = "inst_recovery_01"
    redis_run_id = "redis_recovery_01"
    build_id = "build_recovery_01"
    admin_password = "RecoveryAdmin!1"

    manifest_path = res_root / "resources.json"
    manifest_path.write_text(
        json.dumps(
            {
                "schema_version": 2,
                "run_id": run_id,
                "resource_root": str(res_root),
                "mysql_port": 39941,
                "redis_port": 39942,
                "redis_run_id": redis_run_id,
                "allowed_redis_dbs": [0],
            }
        ),
        encoding="utf-8",
    )

    state = {"refresh_succeeds": True}

    def render_html() -> str:
        return """<!doctype html>
<html>
  <head><meta charset="utf-8"><title>Auth Recovery Stub</title></head>
  <body>
    <div id="app"></div>
    <section id="login-view">
      <input type="text" placeholder="请输入用户名" />
      <input type="password" placeholder="密码" />
      <button type="button" id="login-btn">login</button>
    </section>
    <main id="__vben_main_content" style="display:none">
      <button type="button" id="clear-btn">清空当前库</button>
    </main>
    <div id="clear-dialog" role="alertdialog" aria-labelledby="clear-title" style="display:none">
      <h2 id="clear-title">清空当前 Redis 库</h2>
      <p>FLUSHDB</p>
      <input type="text" aria-label="请输入 CLEAR" />
      <button type="button" id="cancel-btn">取消</button>
    </div>
    <script>
      const route = { value: { path: '/' } };
      const saved = localStorage.getItem('stub_login');
      let currentLogin = saved === null ? null : AuditSession.decodeLoginResult(JSON.parse(saved), '登录');
      function syncRoute() {
        const raw = window.location.hash.startsWith('#') ? window.location.hash.slice(1) : '/';
        route.value.path = raw || '/';
        const onAuth = route.value.path.startsWith('/auth/');
        document.querySelector('#login-view').style.display = onAuth ? 'block' : 'none';
        document.querySelector('#__vben_main_content').style.display = onAuth ? 'none' : 'block';
        if (!onAuth && currentLogin !== null) {
          fetch('/admin-api/system/auth/get-permission-info', {
            headers: { Authorization: 'Bearer ' + currentLogin.accessToken }
          });
        }
      }
      window.addEventListener('hashchange', syncRoute);
      syncRoute();
      document.querySelector('#app').__vue_app__ = {
        config: { globalProperties: { $router: { currentRoute: route } } }
      };
      document.querySelector('#login-btn').addEventListener('click', async () => {
        const username = document.querySelector('input[placeholder="请输入用户名"]').value;
        const password = document.querySelector('input[placeholder="密码"]').value;
        const res = await fetch('/admin-api/system/auth/login', {
          method: 'POST',
          headers: { 'Content-Type': 'application/json' },
          body: JSON.stringify({ username, password }),
        });
        const data = await res.json();
        if (data.code === 0) {
          currentLogin = AuditSession.decodeLoginResult(data.data, '登录');
          localStorage.setItem('stub_login', JSON.stringify(currentLogin));
        }
        window.location.hash = '#/home';
        syncRoute();
      });
      document.querySelector('#clear-btn').addEventListener('click', async () => {
        try {
          await AuditSession.createClient(currentLogin).get('/system/permission/role/page?page=1&pageSize=20');
        } catch (error) {
          if (error.code !== 1004004) throw error;
        }
        document.querySelector('#clear-dialog').style.display = 'block';
      });
      document.querySelector('#cancel-btn').addEventListener('click', () => {
        document.querySelector('#clear-dialog').style.display = 'none';
      });
    </script>
  </body>
</html>"""

    binding_doc: dict[str, object] = {}

    class StubHandler(http.server.BaseHTTPRequestHandler):
        def log_message(self, fmt, *args):
            pass

        def _send_json(self, payload, status=200):
            raw = json.dumps(payload).encode("utf-8")
            self.send_response(status)
            self.send_header("Content-Type", "application/json; charset=utf-8")
            self.send_header("Content-Length", str(len(raw)))
            self.end_headers()
            self.wfile.write(raw)

        def do_GET(self):
            if self.path == "/openapi.json":
                self._send_json({"paths": {"/admin-api/system/auth/login": {"post": {}}}})
                return
            parsed = urlsplit(self.path)
            auth_header = self.headers.get("Authorization")
            if parsed.path == "/admin-api/__test_binding":
                self._send_json(binding_doc)
                return
            if parsed.path == "/admin-api/system/auth/get-permission-info":
                self._send_json(
                    {
                        "code": 0,
                        "data": {"user": {"id": "73", "username": "admin"}, "menus": []},
                    }
                )
                return
            if parsed.path == "/admin-api/system/permission/role/page":
                if auth_header == "Bearer rotated-after-1004004":
                    self._send_json(
                        {"code": 0, "data": {"items": [], "total": 0}, "message": "", "error": None}
                    )
                else:
                    self._send_json(
                        {"code": 1_004_004, "message": "登录态已撤销", "data": None, "error": None}
                    )
                return
            html = _session_page(render_html(), client_bundle)
            self.send_response(200)
            self.send_header("Content-Type", "text/html; charset=utf-8")
            self.send_header("Content-Length", str(len(html)))
            self.end_headers()
            self.wfile.write(html)

        def do_POST(self):
            parsed = urlsplit(self.path)
            length = int(self.headers.get("Content-Length", "0"))
            if length > 0:
                self.rfile.read(length)
            if parsed.path == "/admin-api/system/auth/login":
                self._send_json(
                    {"code": 0, "data": {"accessToken": "initial-before-rotation", "userId": "73"}}
                )
                return
            if parsed.path == "/admin-api/system/auth/refresh-token":
                if state["refresh_succeeds"]:
                    self._send_json(
                        {
                            "code": 0,
                            "data": {"accessToken": "rotated-after-1004004", "userId": "73"},
                            "message": "",
                            "error": None,
                        }
                    )
                else:
                    self._send_json(
                        {"code": 1_004_004, "message": "登录态已撤销", "data": None, "error": None}
                    )
                return
            self._send_json({"code": 0, "data": True})

    srv = http.server.ThreadingHTTPServer(("127.0.0.1", 0), StubHandler)
    thread = threading.Thread(target=srv.serve_forever, daemon=True)
    thread.start()
    port = srv.server_address[1]
    try:
        origin = f"http://localhost:{port}"
        binding_doc.update(
            {
                "auditRunId": audit_run_id,
                "instanceToken": instance_token,
                "buildId": build_id,
                "basePath": "/",
                "resourceRunId": run_id,
                "resourceRoot": str(res_root),
                "origin": origin,
                "apiPort": port,
                "webPort": port,
                "database": "recovery_stub_db",
                "mysqlPort": 39941,
                "redisPort": 39942,
                "redisRunId": redis_run_id,
                "redisDb": 0,
                "lockHeld": True,
            }
        )
        server_doc = {
            **binding_doc,
            "pythonExecutable": sys.executable,
            "resourceManifest": str(manifest_path),
            "workDir": str(work_dir),
            "adminPassword": admin_password,
        }
        (work_dir / "server.json").write_text(json.dumps(server_doc), encoding="utf-8")

        base_env = dict(
            os.environ,
            DUSHAN_AUDIT_WORKDIR=str(work_dir),
            PLAYWRIGHT_ENTRY=playwright_entry,
            DUSHAN_AUDIT_CASE_FILTER="缓存管理",
            TEMP=str(tmp_path),
            TMP=str(tmp_path),
            TMPDIR=str(tmp_path),
        )
        for key in ("DUSHAN_AUDIT_SERVER", "DUSHAN_AUDIT_BROWSER", "DUSHAN_AUDIT_PROFILE"):
            base_env.pop(key, None)

        state["refresh_succeeds"] = True
        ok_proc = subprocess.run(
            [node_exe, str(run_mjs), "primary-finish", "revoked-recovered"],
            cwd=tmp_path,
            env={**base_env, "DUSHAN_AUDIT_PROFILE": "profile-ok"},
            capture_output=True,
            text=True,
            encoding="utf-8",
            timeout=60,
        )
        assert ok_proc.returncode == 0, ok_proc.stdout + ok_proc.stderr
        ok_calls = json.loads(
            (work_dir / "browser/revoked-recovered/calls.json").read_text(encoding="utf-8")
        )
        revoked_calls = [item for item in ok_calls if item.get("code") == 1_004_004]
        assert len(revoked_calls) == 1
        assert revoked_calls[0]["reason"] == "recovered"
        ok_summary = json.loads(
            (work_dir / "browser/revoked-recovered/phase-summary.json").read_text(encoding="utf-8")
        )
        assert ok_summary["status"] == "passed"
        assert ok_summary["tokenRotations"] >= 1

        state["refresh_succeeds"] = False
        fail_proc = subprocess.run(
            [node_exe, str(run_mjs), "primary-finish", "revoked-refresh-failed"],
            cwd=tmp_path,
            env={**base_env, "DUSHAN_AUDIT_PROFILE": "profile-fail"},
            capture_output=True,
            text=True,
            encoding="utf-8",
            timeout=60,
        )
        assert fail_proc.returncode != 0
        fail_results = json.loads(
            (work_dir / "browser/revoked-refresh-failed/results.json").read_text(encoding="utf-8")
        )
        assert fail_results[0]["status"] == "failed"
        fail_calls = json.loads(
            (work_dir / "browser/revoked-refresh-failed/calls.json").read_text(encoding="utf-8")
        )
        revoked_fail_calls = [item for item in fail_calls if item.get("code") == 1_004_004]
        assert len(revoked_fail_calls) == 2
        assert all(item["reason"] == "business-error" for item in revoked_fail_calls)
    finally:
        srv.shutdown()
        srv.server_close()


def test_response_body_read_completes_before_navigation_and_cleanup(tmp_path):
    """验证导航与失败清理前等待在途请求及响应体读取完成，且不设接口白名单（真实不可读仍报错）。"""
    import http.server
    import threading
    import time
    from urllib.parse import parse_qs, urlsplit

    repo_root = Path(__file__).resolve().parents[2]
    run_mjs = repo_root / "dushan-test/tools/frontend-audit/run.mjs"
    node_exe = shutil.which("node")
    assert node_exe is not None, "测试需要 node 可执行文件"

    playwright_entry = os.environ.get("PLAYWRIGHT_ENTRY")
    if playwright_entry is None:
        candidate = (
            repo_root
            / "dushan-frontend/node_modules/.pnpm/playwright@1.60.0/node_modules/playwright/index.mjs"
        )
        if candidate.is_file():
            playwright_entry = str(candidate)
    if playwright_entry is None:
        pytest.skip("当前环境未安装本地 Playwright")

    temp_root = tmp_path / "Temp"
    res_root = temp_root / "test-resources"
    work_dir = temp_root / "audit-response-timing"
    for folder in (res_root, work_dir):
        folder.mkdir(parents=True)

    run_id = "run_timing_01"
    audit_run_id = "audit_timing_01"
    instance_token = "inst_timing_01"
    redis_run_id = "redis_timing_01"
    build_id = "build_timing_01"
    admin_password = "TimingAdmin!1"

    manifest_path = res_root / "resources.json"
    manifest_path.write_text(
        json.dumps(
            {
                "schema_version": 2,
                "run_id": run_id,
                "resource_root": str(res_root),
                "mysql_port": 39951,
                "redis_port": 39952,
                "redis_run_id": redis_run_id,
                "allowed_redis_dbs": [0],
            }
        ),
        encoding="utf-8",
    )

    state = {
        "dialog_mode": "el_message_box",
        "empty_unread_body": False,
        "unread_stages": set(),
    }

    def render_html() -> str:
        dialog_html = (
            """<div id="clear-dialog" role="alertdialog" aria-labelledby="clear-title" style="display:none">
              <h2 id="clear-title">清空当前 Redis 库</h2>
              <p>FLUSHDB</p>
              <input type="text" aria-label="请输入 CLEAR" />
              <button type="button" id="cancel-btn">取消</button>
            </div>"""
            if state["dialog_mode"] == "alertdialog"
            else """<div id="clear-dialog" class="el-message-box" style="display:none">
              <p>FLUSHDB</p><button type="button" id="cancel-btn">取消</button>
            </div>"""
        )
        return f"""<!doctype html>
<html>
  <head><meta charset="utf-8"><title>Response Timing Stub</title></head>
  <body>
    <div id="app"></div>
    <section id="login-view">
      <input type="text" placeholder="请输入用户名" />
      <input type="password" placeholder="密码" />
      <button type="button" id="login-btn">login</button>
    </section>
    <main id="__vben_main_content" style="display:none">
      <button type="button" id="clear-btn">清空当前库</button>
    </main>
    {dialog_html}
    <script>
      const route = {{ value: {{ path: '/' }} }};
      let currentToken = localStorage.getItem('stub_token') || '';
      function syncRoute() {{
        const raw = window.location.hash.startsWith('#') ? window.location.hash.slice(1) : '/';
        route.value.path = raw || '/';
        const onAuth = route.value.path.startsWith('/auth/');
        document.querySelector('#login-view').style.display = onAuth ? 'block' : 'none';
        document.querySelector('#__vben_main_content').style.display = onAuth ? 'none' : 'block';
        if (!onAuth && currentToken) {{
          fetch('/admin-api/system/auth/get-permission-info', {{
            headers: {{ Authorization: 'Bearer ' + currentToken }}
          }});
          const stage = route.value.path === '/home' ? 'home-mount' : 'route-mount';
          fetch('/admin-api/system/notification/message/get-unread-count?stage=' + stage, {{
            headers: {{ Authorization: 'Bearer ' + currentToken }}
          }});
        }}
      }}
      window.addEventListener('hashchange', syncRoute);
      syncRoute();
      document.querySelector('#app').__vue_app__ = {{
        config: {{ globalProperties: {{ $router: {{ currentRoute: route }} }} }}
      }};
      document.querySelector('#login-btn').addEventListener('click', async () => {{
        const username = document.querySelector('input[placeholder="请输入用户名"]').value;
        const password = document.querySelector('input[placeholder="密码"]').value;
        const res = await fetch('/admin-api/system/auth/login', {{
          method: 'POST',
          headers: {{ 'Content-Type': 'application/json' }},
          body: JSON.stringify({{ username, password }}),
        }});
        const data = await res.json();
        if (data.code === 0) {{
          currentToken = data.data.accessToken;
          localStorage.setItem('stub_token', currentToken);
        }}
        window.location.hash = '#/home';
        syncRoute();
      }});
      document.querySelector('#clear-btn').addEventListener('click', () => {{
        fetch('/admin-api/system/notification/message/get-unread-count?stage=pre-cleanup', {{
          headers: {{ Authorization: 'Bearer ' + currentToken }}
        }});
        document.querySelector('#clear-dialog').style.display = 'block';
      }});
      document.querySelector('#cancel-btn').addEventListener('click', () => {{
        document.querySelector('#clear-dialog').style.display = 'none';
      }});
    </script>
  </body>
</html>"""

    binding_doc: dict[str, object] = {}

    class StubHandler(http.server.BaseHTTPRequestHandler):
        def log_message(self, fmt, *args):
            pass

        def _send_json(self, payload, status=200, body_delay_seconds=0.0):
            raw = json.dumps(payload).encode("utf-8")
            self.send_response(status)
            self.send_header("Content-Type", "application/json; charset=utf-8")
            self.send_header("Content-Length", str(len(raw)))
            self.end_headers()
            try:
                self.wfile.flush()
                if body_delay_seconds > 0:
                    time.sleep(body_delay_seconds)
                self.wfile.write(raw)
                self.wfile.flush()
            except (BrokenPipeError, ConnectionResetError):
                return

        def do_GET(self):
            if self.path == "/openapi.json":
                self._send_json({"paths": {"/admin-api/system/auth/login": {"post": {}}}})
                return
            parsed = urlsplit(self.path)
            if parsed.path == "/admin-api/__test_binding":
                self._send_json(binding_doc)
                return
            if parsed.path == "/admin-api/system/auth/get-permission-info":
                self._send_json(
                    {
                        "code": 0,
                        "data": {"user": {"id": "77", "username": "admin"}, "menus": []},
                    }
                )
                return
            if parsed.path == "/admin-api/system/notification/message/get-unread-count":
                stage = parse_qs(parsed.query).get("stage", ["unknown"])[0]
                state["unread_stages"].add(stage)
                if state["empty_unread_body"] and stage == "route-mount":
                    self.send_response(200)
                    self.send_header("Content-Type", "application/json; charset=utf-8")
                    self.send_header("Content-Length", "0")
                    self.end_headers()
                    return
                # 先返回响应头再延迟写出响应体，稳定放大导航/重载与响应体读取的竞态窗口。
                self._send_json({"code": 0, "data": 2}, body_delay_seconds=0.2)
                return
            html = render_html().encode("utf-8")
            self.send_response(200)
            self.send_header("Content-Type", "text/html; charset=utf-8")
            self.send_header("Content-Length", str(len(html)))
            self.end_headers()
            self.wfile.write(html)

        def do_POST(self):
            parsed = urlsplit(self.path)
            length = int(self.headers.get("Content-Length", "0"))
            if length > 0:
                self.rfile.read(length)
            if parsed.path == "/admin-api/system/auth/login":
                self._send_json(
                    {"code": 0, "data": {"accessToken": "timing-access-token", "userId": "77"}}
                )
                return
            self._send_json({"code": 0, "data": True})

    srv = http.server.ThreadingHTTPServer(("127.0.0.1", 0), StubHandler)
    thread = threading.Thread(target=srv.serve_forever, daemon=True)
    thread.start()
    port = srv.server_address[1]
    try:
        origin = f"http://localhost:{port}"
        binding_doc.update(
            {
                "auditRunId": audit_run_id,
                "instanceToken": instance_token,
                "buildId": build_id,
                "basePath": "/",
                "resourceRunId": run_id,
                "resourceRoot": str(res_root),
                "origin": origin,
                "apiPort": port,
                "webPort": port,
                "database": "timing_stub_db",
                "mysqlPort": 39951,
                "redisPort": 39952,
                "redisRunId": redis_run_id,
                "redisDb": 0,
                "lockHeld": True,
            }
        )
        server_doc = {
            **binding_doc,
            "pythonExecutable": sys.executable,
            "resourceManifest": str(manifest_path),
            "workDir": str(work_dir),
            "adminPassword": admin_password,
        }
        (work_dir / "server.json").write_text(json.dumps(server_doc), encoding="utf-8")

        base_env = dict(
            os.environ,
            DUSHAN_AUDIT_WORKDIR=str(work_dir),
            PLAYWRIGHT_ENTRY=playwright_entry,
            DUSHAN_AUDIT_CASE_FILTER="缓存管理",
            TEMP=str(tmp_path),
            TMP=str(tmp_path),
            TMPDIR=str(tmp_path),
        )
        for key in ("DUSHAN_AUDIT_SERVER", "DUSHAN_AUDIT_BROWSER", "DUSHAN_AUDIT_PROFILE"):
            base_env.pop(key, None)

        # 1. 失败清理路径：失败前与清理后的延迟响应体都必须完整读完，不得出现未归属 readError 或请求中断。
        state["dialog_mode"] = "el_message_box"
        state["empty_unread_body"] = False
        cleanup_proc = subprocess.run(
            [node_exe, str(run_mjs), "primary-finish", "cleanup-body-timing"],
            cwd=tmp_path,
            env={**base_env, "DUSHAN_AUDIT_PROFILE": "profile-cleanup"},
            capture_output=True,
            text=True,
            encoding="utf-8",
            timeout=60,
        )
        assert cleanup_proc.returncode != 0
        cleanup_results = json.loads(
            (work_dir / "browser/cleanup-body-timing/results.json").read_text(encoding="utf-8")
        )
        assert cleanup_results[0]["status"] == "failed"
        assert cleanup_results[0]["error"] == "timeout"
        assert "cleanupError" not in cleanup_results[0]
        cleanup_summary = json.loads(
            (work_dir / "browser/cleanup-body-timing/phase-summary.json").read_text(
                encoding="utf-8"
            )
        )
        assert cleanup_summary["phaseFailures"] == []
        cleanup_failed_reqs = json.loads(
            (work_dir / "browser/cleanup-body-timing/failed-requests.json").read_text(
                encoding="utf-8"
            )
        )
        assert cleanup_failed_reqs == []
        cleanup_calls = json.loads(
            (work_dir / "browser/cleanup-body-timing/calls.json").read_text(encoding="utf-8")
        )
        unread_calls = [
            item
            for item in cleanup_calls
            if item["route"] == "/admin-api/system/notification/message/get-unread-count"
        ]
        assert {"home-mount", "route-mount", "pre-cleanup"} <= state["unread_stages"]
        assert len(unread_calls) >= 3
        assert all(item["reason"] == "ok" and item["code"] == 0 for item in unread_calls)
        assert "stage=" not in json.dumps(cleanup_calls)

        # 2. 正常导航路径：延迟响应体在导航前与阶段收尾前均被完整读取。
        state["dialog_mode"] = "alertdialog"
        state["empty_unread_body"] = False
        nav_proc = subprocess.run(
            [node_exe, str(run_mjs), "primary-finish", "nav-body-timing"],
            cwd=tmp_path,
            env={**base_env, "DUSHAN_AUDIT_PROFILE": "profile-nav"},
            capture_output=True,
            text=True,
            encoding="utf-8",
            timeout=60,
        )
        assert nav_proc.returncode == 0, nav_proc.stdout + nav_proc.stderr
        nav_summary = json.loads(
            (work_dir / "browser/nav-body-timing/phase-summary.json").read_text(encoding="utf-8")
        )
        assert nav_summary["phaseFailures"] == []
        nav_calls = json.loads(
            (work_dir / "browser/nav-body-timing/calls.json").read_text(encoding="utf-8")
        )
        assert all(item["reason"] == "ok" for item in nav_calls)

        # 3. 负向断言：即使对同一通知未读接口，真实空响应体仍必须记录 empty-response 并判失败（无白名单）。
        state["dialog_mode"] = "alertdialog"
        state["empty_unread_body"] = True
        broken_proc = subprocess.run(
            [node_exe, str(run_mjs), "primary-finish", "unread-empty-fails"],
            cwd=tmp_path,
            env={**base_env, "DUSHAN_AUDIT_PROFILE": "profile-broken"},
            capture_output=True,
            text=True,
            encoding="utf-8",
            timeout=60,
        )
        assert broken_proc.returncode != 0
        broken_calls = json.loads(
            (work_dir / "browser/unread-empty-fails/calls.json").read_text(encoding="utf-8")
        )
        broken_unread = [
            item
            for item in broken_calls
            if item["route"] == "/admin-api/system/notification/message/get-unread-count"
            and item["reason"] == "empty-response"
        ]
        assert len(broken_unread) == 1
    finally:
        srv.shutdown()
        srv.server_close()


def _audit_node(tmp_path: Path, script: str):
    audit = Path(__file__).resolve().parents[1] / "tools/frontend-audit"
    result = subprocess.run(
        [
            "node",
            "--input-type=module",
            "-e",
            f"""
import assert from 'node:assert/strict';
import {{ readFile, readdir, writeFile }} from 'node:fs/promises';
import {{ join }} from 'node:path';
const work = process.cwd();
const audit = {json.dumps(audit.as_uri() + "/")};
const module = name => import(new URL(name + '.mjs', audit));
{script}
""",
        ],
        cwd=tmp_path,
        capture_output=True,
        text=True,
        encoding="utf-8",
        timeout=20,
    )
    assert result.returncode == 0, result.stdout + result.stderr
    return result.stdout + result.stderr


@pytest.fixture(scope="module")
def audit_session_bundle(tmp_path_factory):
    """让内存页面和回环替身共用实际请求包和会话拦截器。"""
    repo = Path(__file__).resolve().parents[2]
    frontend = repo / "dushan-frontend"
    playwright_entry = os.environ.get("PLAYWRIGHT_ENTRY")
    if playwright_entry is None:
        candidate = (
            repo
            / "dushan-frontend/node_modules/.pnpm/playwright@1.60.0/node_modules/playwright/index.mjs"
        )
        if candidate.is_file():
            playwright_entry = str(candidate)
    if playwright_entry is None:
        pytest.skip("当前环境未安装本地 Playwright")

    assert (frontend / "node_modules/vite").is_dir(), "浏览器请求测试需要已安装的管理端依赖"
    directory = tmp_path_factory.mktemp("audit-client")
    result = subprocess.run(
        [
            "node",
            "--input-type=module",
            "-e",
            """
import {build} from 'vite';
import {resolve} from 'node:path';
const [entry, cacheDir] = process.argv.slice(1);
const bundle = await build({
  configFile:false, envDir:false, cacheDir, logLevel:'error',
  define:{'process.env.NODE_ENV':JSON.stringify('production')},
  resolve:{alias:{'@vben/request':resolve('packages/effects/request/src/index.ts')}},
  build:{write:false, lib:{entry,name:'AuditSession',formats:['iife']}},
});
const [{output}] = bundle;
process.stdout.write(output.find(file=>file.type==='chunk' && file.isEntry).code);
""",
            str(repo / "dushan-test/frontend/audit-session.ts"),
            str(directory / "vite"),
        ],
        cwd=frontend,
        capture_output=True,
        timeout=45,
    )
    assert result.returncode == 0, result.stderr.decode("utf-8")
    path = directory / "client.js"
    temporary = directory / "client.tmp"
    temporary.write_bytes(result.stdout)
    temporary.replace(path)
    return playwright_entry, path


def _session_page(html: str, bundle: Path) -> bytes:
    client = bundle.read_text(encoding="utf-8")
    return html.replace("</head>", f"<script>{client}</script></head>", 1).encode("utf-8")


def test_audit_observes_real_session_replay(tmp_path, audit_session_bundle):
    playwright_entry, client_bundle = audit_session_bundle
    _audit_node(
        tmp_path,
        f"const bundle={json.dumps(str(client_bundle))};\n"
        f"const playwright={json.dumps(playwright_entry)};\n"
        + r"""
import {pathToFileURL} from 'node:url';
const {chromium} = await import(pathToFileURL(playwright).href);
const {evaluateRecoveryAndFailures,observeActor,requestContext} = await module('recovery');
const origin = 'http://127.0.0.1:41321';
const browser = await chromium.launch({channel:'chrome',chromiumSandbox:true,headless:true,
  timeout:10000, args:['--disable-background-networking']});
try {
  const context = await browser.newContext({serviceWorkers:'block'});
  const sent=[];
  const ticketPath='/admin-api/system/auth/websocket-ticket';
  const login = {accessToken:'first', userId:'31'};
  let refreshed = {accessToken:'next', userId:login.userId};
  await context.route('**/*', async route=>{
    const req=route.request(),url=new URL(req.url());
    if(req.isNavigationRequest()) return route.fulfill({contentType:'text/html',body:'<main></main>'});
    const headers = req.headers();
    sent.push({path:url.pathname,method:req.method(),audit:'x-audit-operation' in headers,
      business:'idempotency-key' in headers});
    const refresh=url.pathname.endsWith('/refresh-token');
    let code=0;
    if(!refresh && headers.authorization==='Bearer first'){
      code=url.pathname===ticketPath?1004004:1004003;
    } else if(!refresh && headers.authorization!=='Bearer next'){
      code=1004001;
    }
    await route.fulfill({json:{
      code,
      data:refresh?refreshed:true, message:'',error:null,
    }});
  });
  const page=await context.newPage();
  const audit=await observeActor(page, path=>path, origin+'/');
  await page.goto(origin,{timeout:4000});
  await page.addScriptTag({path:bundle});
  const missingLogin=await page.evaluate(()=>{
    try {
      AuditSession.createClient({accessToken:'first'});
      return false;
    } catch (error) {
      return error instanceof TypeError && error.message==='登录接口必须返回有效用户编号';
    }
  });
  assert.equal(missingLogin,true);
  assert.equal(sent.length,0);
  const result=await page.evaluate(async identity=>{
    window.client=AuditSession.createClient(identity);
    return window.client.get('/sample');
  },login);
  assert.equal(result,true);
  const [outcome]=await Promise.allSettled([audit.check(3000)]);
  assert.deepEqual(audit.calls.map(item=>[item.http,item.code]),[[200,1004003],[200,0],[200,0]]);
  assert.equal(outcome.status,'fulfilled');
  assert.equal(audit.calls[0].reason,'recovered');
  const operation=call=>requestContext.get(call).operation;
  const initial=operation(audit.calls[0]);
  assert(initial && operation(audit.calls[2])==='retry:'+initial);
  assert(!JSON.stringify(audit.calls).includes(initial));
  await page.evaluate(()=>window.client.get('/sample'));
  await audit.check(3000);
  assert(operation(audit.calls[3]) && operation(audit.calls[3])!==initial);

  // 取票用 POST，服务显式允许重放。
  const ticket=await page.evaluate(identity=>AuditSession.createClient(identity).post(
    '/system/auth/websocket-ticket',{audience:'system'},{allowAuthReplay:true},
  ),login);
  assert.equal(ticket,true);
  await audit.check(3000);
  assert.deepEqual(audit.calls.slice(4).map(({method,route,code})=>[method,route,code]),[
    ['POST',ticketPath,1004004],['POST','/admin-api/system/auth/refresh-token',0],['POST',ticketPath,0],
  ]);
  assert.equal(audit.calls[4].reason,'recovered');
  assert.equal(operation(audit.calls[6]),'retry:'+operation(audit.calls[4]));

  // 关闭自动重放后，由用户再次发起同一 GET，刷新成功仍不能抵掉第一次失败。
  const manual=await page.evaluate(async identity=>{
    const client=AuditSession.createClient(identity);
    const options={allowAuthReplay:false};
    const [first]=await Promise.allSettled([client.get('/sample',options)]);
    return [first.status,first.reason.code,await client.get('/sample',options)];
  },login);
  assert.deepEqual(manual,['rejected',1004003,true]);
  await assert.rejects(audit.check(3000),/接口失败/);
  assert.deepEqual(audit.calls.slice(7).map(item=>item.code),[1004003,0,0]);
  assert.equal(audit.calls[7].reason,'business-error');
  assert.notEqual(operation(audit.calls[7]),operation(audit.calls[9]));
  // 续期身份缺失或换人时，原请求不能重放，失效后的下一次访问也不能发出。
  for (const [reply, expected] of [
    [{accessToken:'next'}, '刷新接口必须返回有效用户编号'],
    [{accessToken:'next',userId:'32'}, '续期用户编号与登录会话不一致'],
  ]) {
    refreshed=reply;
    const start=sent.length;
    const denied=await page.evaluate(async ({identity,expected})=>{
      const client=AuditSession.createClient(identity);
      const [first]=await Promise.allSettled([client.get('/sample')]);
      const [later]=await Promise.allSettled([client.get('/sample')]);
      return [
        first.status==='rejected' && first.reason instanceof TypeError && first.reason.message===expected,
        later.status==='rejected' && later.reason.name==='SessionChangedError',
      ];
    },{identity:login,expected});
    assert.deepEqual(denied,[true,true]);
    await assert.rejects(audit.check(3000),/接口失败/);
    assert.deepEqual(sent.slice(start).map(({method,path})=>[method,path]),[
      ['GET','/admin-api/sample'],['POST','/admin-api/system/auth/refresh-token'],
    ]);
    const attempts=audit.calls.slice(start);
    assert.deepEqual(attempts.map(call=>call.reason),['business-error','ok']);
    assert.deepEqual(evaluateRecoveryAndFailures(attempts),[attempts[0]]);
  }
  assert.equal(sent.length,audit.calls.length);
  assert(sent.every(item=>!item.audit && !item.business));

  // 在适配器处检查原始出站头，避免测试路由的移除行为掩盖跨域预检。
  async function outgoing(tab,url) {
    return tab.evaluate(async target=>{
      const client=AuditSession.createClient({accessToken:'ordinary',userId:'52'});
      const request=await client.get(target,{adapter:async config=>({
        config,headers:{},status:200,statusText:'OK',
        data:{code:0,data:Object.keys(config.headers).map(key=>key.toLowerCase()),
          error:null,message:''},
      })});
      return request.filter(name=>['idempotency-key','x-audit-operation'].includes(name));
    },url);
  }
  assert.deepEqual(await outgoing(page,'http://localhost:41322/admin-api/sample'),[]);
  const ordinary=await context.newPage();
  await ordinary.goto(origin,{timeout:4000});
  await ordinary.addScriptTag({path:bundle});
  assert.deepEqual(await outgoing(ordinary,'/sample'),[]);
} finally {
  await browser.close();
}
""",
    )


def test_audit_matrix_requires_observed_admin_denials(tmp_path):
    _audit_node(
        tmp_path,
        """
const {default: matrix} = await module('auth-matrix');
const {beginPhase,writePhaseResult,readPhaseResult,routeTemplate,requestRecord}=await module('evidence');
const {beginProbe,trackRequest,trackResponse}=await module('recovery');
const admin='/admin-api/sample/{id}';
const protectedOp={'x-route-access':{mode:'protected'}};
const publicOp={'x-route-access':{mode:'public'}};
const full={
  '/app-api/sample':{get:protectedOp},
  [admin]:{get:protectedOp,put:protectedOp,post:publicOp},
};
async function run(paths, filter, fault) {
  const attemptId=await beginPhase(work);
  const results=[], failures=[];
  const matchesFilter=name=>filter===null || filter.test(name);
  let calls,requests=0;
  const api={output:work,assert,goto:async()=>{},readOpenApiSpec:async()=>({paths}),matchesFilter,
    test:async(name,action)=>{
      if(!matchesFilter(name)) return {status:'not-run'};
      calls=[];
      await action();
      const entry={name,status:'passed',requests:calls};
      results.push(entry);
      return entry;
    },
    request:async(path,opts)=>{
      requests++;
      assert.equal(opts.auth,false);
      assert.equal(opts.credentials,'omit');
      assert.equal(opts.expectedCode,1004001);
      const method=fault==='wrong-method'?'POST':fault==='repeated-get'?'GET':opts.method;
      const route=fault==='wrong-route'?'/admin-api/unrelated':routeTemplate(path,paths);
      const url='https://example.invalid'+path;
      const source=fault==='wrong-source'?'browser-api':'browser-api-anonymous';
      const marker=beginProbe(source,method,url,1004001);
      const headers={'x-audit-probe':marker};
      if(fault==='authenticated') headers.authorization='synthetic';
      const req={method:()=>method,url:()=>url,headers:()=>headers,
        frame:()=>api,postData:()=>null};
      trackRequest(req,'ui','case',true,route);
      const record=requestRecord(method,route,fault==='http'?401:200,fault==='business'?0:1004001);
      trackResponse(req,record);
      if(fault!=='missing') calls.push(record);
      if(fault==='duplicate') calls.push(record);
      return {http:200,body:{code:1004001}};
    }};
  let anonymousCoverage;
  try {
    anonymousCoverage={...await matrix(api),filtered:filter!==null};
  } catch (error) {
    assert.match(error.message,/没有选中受保护|实测匿名拒绝|匿名拒绝与本次探针不符/);
    failures.push({kind:'phase-exception'});
  }
  const meta={attemptId,phase:'auth-matrix',evidencePhase:'auth-matrix'};
  if (anonymousCoverage) meta.anonymousCoverage=anonymousCoverage;
  const summary=await writePhaseResult(work,work,results,failures,meta);
  assert.deepEqual(await readPhaseResult(work,work,attemptId),summary);
  return {requests,summary};
}
for(const paths of [{},{'/app-api/sample':{get:protectedOp}},{[admin]:{get:publicOp}}]) {
  const {requests,summary}=await run(paths,null);
  assert.equal(requests,0);
  assert.equal(summary.status,'failed');
}
const onlyDeclaration=await run(full,/^OpenAPI/);
assert.equal(onlyDeclaration.requests,0);
assert.equal(onlyDeclaration.summary.status,'failed');
for(const fault of ['missing','duplicate','wrong-method','wrong-route','repeated-get',
  'wrong-source','http','business','authenticated']) {
  const {summary}=await run(full,null,fault);
  assert.equal(summary.status,'failed',fault);
}
const partial=await run(full,/匿名鉴权 GET/);
assert.equal(partial.requests,1);
assert.equal(partial.summary.status,'partial');
assert.deepEqual(partial.summary.anonymousCoverage,{expected:2,selected:1,verified:1,filtered:true});
assert.equal((await run(full,/.*/)).summary.status,'partial');
const all=await run(full,null);
assert.equal(all.requests,2);
assert.equal(all.summary.status,'passed');
assert.deepEqual(all.summary.anonymousCoverage,{expected:2,selected:2,verified:2,filtered:false});
""",
    )


def test_audit_evidence_excludes_private_text_and_qr_content(tmp_path):
    output = _audit_node(
        tmp_path,
        r"""
const marker = 'PRIVATE_SENTINEL';
const {
  atomicWriteJson, capturePageEvidence, failureReason, observePageErrors,
  readResponse, routeTemplate, writePhaseResult,
} = await module('evidence');
const {EventEmitter} = await import('node:events');
const page = new EventEmitter();
const errors = [];
observePageErrors(page, reason => errors.push(reason));
page.emit('pageerror', new Error(marker));
page.emit('console', {type:() => 'error', text:() => 'TypeError: ' + marker});
assert.deepEqual(errors, ['page-error', 'console-error']);
const safeRoute = '/admin-api/sample/{id}';
const url = new URL('https://example.invalid/admin-api/sample/' + marker + '?q=' + marker);
const record = {method:'GET', route:routeTemplate(url.pathname, {[safeRoute]:{}}), http:200};
assert.equal(record.route, safeRoute);
const validId = 'abcd'.repeat(8);
const headers = () => ({'content-type':'application/json'});
await readResponse(record, {headers, text:async () => JSON.stringify({
  code:42, message:marker, data:marker, traceId:validId,
})});
assert.deepEqual(record, {
  method:'GET', route:safeRoute, http:200, code:42, reason:'business-error', traceId:validId,
});
const unreadable = {method:'GET', route:routeTemplate(url.pathname, {}), http:200};
await readResponse(unreadable, {headers, text:async () => {throw Error(marker);}});
assert.equal(unreadable.reason,'response-read-error');
const requests = [record, unreadable];
await atomicWriteJson(join(work,'calls.json'), requests);
await atomicWriteJson(join(work,'page-errors.json'), errors);
const result = {status:'failed', error:failureReason(new Error(marker)), requests};
console.log(JSON.stringify(await writePhaseResult(work, work, [result], [], {phase:'test', attemptId:'test'})));
page.url = () => 'https://example.invalid/#/auth/qr-scan?ticket=' + marker;
await capturePageEvidence(page, join(work,'qr'));
assert.equal(await readFile(join(work,'qr.txt'),'utf8'), '敏感页不采集');
page.url = () => 'https://example.invalid/#/home';
page.locator = selector => ({selector, count:async () => 2, innerText:async () => marker});
let masked = false;
page.screenshot = async ({mask, style}) => {
  masked = mask[0].selector.includes('form') && style.includes('transparent');
};
await capturePageEvidence(page, join(work,'layout'));
assert(!masked);
const {default: matrix} = await module('auth-matrix');
const {controls} = await module('ui');
const body = {code: 1004001, message: marker, error: marker, traceId: marker};
const path = '/admin-api/sample';
const route = {get: {'x-route-access': {mode: 'protected'}}};
const {requestContext}=await module('recovery');
const calls=[];
const test = async (name, action) => {
  await action();
  return {status:'passed',requests:calls};
};
await matrix({goto: async () => {}, output: work, test, assert, matchesFilter:()=>true,
  readOpenApiSpec: async () => ({paths: {[path]: route}}),
  request: async () => {
    const call = {method:'GET',route:path,http:200};
    await readResponse(call,{headers:()=>({'content-type':'application/json'}),
      text:async()=>JSON.stringify(body)});
    requestContext.set(call,{source:'browser-api-anonymous',expectedRecord:call,expectedCode:body.code});
    calls.push(call);
    return {http:200,body};
  }});
assert.equal(JSON.parse(await readFile(join(work,'anonymous-matrix.json'))).length,1);
const response = {status:()=>200, headers: () => ({'content-type': 'application/json'}),
  text: async () => JSON.stringify(body)};
const ui = controls({waitForResponse: async () => response}, assert);
await assert.rejects(ui.responseDuring(path, 'GET', async () => {}), error => {
  console.log(error.message);
  return error.code === 'ERR_ASSERTION';
});
const qr = await readFile(new URL('../qr-login-browser.mjs', audit), 'utf8');
const decode = qr.slice(qr.indexOf('async function code('), qr.indexOf('function video('));
const code = Function('jsQR', 'assert', 'routeUrl', decode + '\nreturn code;')(
  () => ({data: marker}), assert, () => 'https://example.invalid/qr');
await assert.rejects(code({locator: () => ({waitFor: async () => {},
  evaluate: async () => ({rgba: []})}), waitForFunction: async () => {}}), error => {
  console.log(error.message);
  return error.code === 'ERR_ASSERTION';
});
""",
    )
    assert "PRIVATE_SENTINEL" not in output
    assert (tmp_path / "anonymous-matrix.json").is_file()
    assert sum(p.read_bytes().count(b"PRIVATE_SENTINEL") for p in tmp_path.iterdir()) == 0


def test_audit_recovery_cannot_match_unrelated_requests(tmp_path):
    _audit_node(
        tmp_path,
        """
const {trackRequest, trackResponse, requestContext, evaluateRecoveryAndFailures: evaluate,
  REFRESH_TOKEN_PATH} = await module('recovery');
const {reason, requestRecord} = await module('evidence');
const path = '/admin-api/sample/{id}';
const frame = {};
function send({source='ui', url='/admin-api/sample/1?page=1', data='obj', auth='before',
               key='unique',replay=false}={}) {
  const request = {
    url: () => 'https://example.invalid' + url,
    postData: () => data,
    headers: () => ({authorization:auth,'idempotency-key':'reused-business-key',
      'x-audit-operation':replay && key ? 'retry:'+key : key}),
    frame: () => frame,
  };
  trackRequest(request, source, 'case', true);
  return request;
}
function response(request, code, method='PUT', route=path) {
  const record = requestRecord(method, route, 200, code);
  trackResponse(request, record);
  return record;
}
const failed = (code=1004003) => response(send(), code);
const retry = (args, method) => response(send({auth:'after', replay:true, ...args}), 0, method);
function refresh(code=0, source='ui') {
  const record = response(send({source, url:REFRESH_TOKEN_PATH, key:'refresh'}), code, 'POST', REFRESH_TOKEN_PATH);
  if (code === 0) requestContext.get(record).issued = 'after';
  return record;
}
for (const code of [1004003, 1004004]) {
  const ok = [failed(code), refresh(), retry()];
  assert.deepEqual(evaluate(ok), []);
  assert.equal(ok[0].reason, reason.recovered);
}
assert.equal(evaluate([failed(),refresh(),retry({key:'manual'})]).length,1);
assert.equal(evaluate([failed(),refresh(),retry({replay:false})]).length,1);
assert.equal(evaluate([response(send({key:null}),1004003),refresh(),retry({key:null})]).length,1);
// 两个独立首包重用了观察号，无法把重试唯一归属给其中任一个。
const reused = [failed(),failed(1004004),refresh(),retry()];
assert.deepEqual(evaluate(reused), reused.slice(0,2));
const first = failed(), second = response(send({key:'independent'}),1004004);
const once = [first, second, refresh(), retry()];
assert.deepEqual(evaluate(once), [second]);
assert.deepEqual(evaluate(once), [second]);
assert.equal(first.reason, reason.recovered);
assert.equal(evaluate([failed(), refresh(), retry({source:'browser-api'})]).length, 1);
assert.equal(evaluate([failed(), refresh(0,'browser-api'), retry()]).length, 1);
assert.equal(evaluate([failed(), refresh(), retry({auth:'unrelated'})]).length, 1);
assert.equal(evaluate([failed(), refresh(), retry({url:'/admin-api/sample/1?page=2'})]).length, 1);
assert.equal(evaluate([failed(), refresh(), retry({data:'changed'})]).length, 1);
assert.equal(evaluate([failed(), refresh(), retry({}, 'GET')]).length, 1);
assert.equal(evaluate([failed(), refresh(1004004)]).length, 2);
assert.equal(evaluate([refresh(1004004), refresh(), refresh()]).length, 1);
assert.equal(evaluate([failed(), retry()]).length, 1);
assert.equal(evaluate([failed(), refresh()]).length, 1);
const original = failed(), early = send({auth:'after',replay:true});
assert.equal(evaluate([original, refresh(), response(early, 0)]).length, 1);
const untracked = structuredClone([failed(), failed(), refresh(), retry()]);
assert.equal(evaluate(untracked).length, 2);
const broken = failed();
broken.reason = reason.unreadable;
assert.deepEqual(evaluate([broken, refresh(), retry()]), [broken]);
assert(!JSON.stringify(untracked).includes('page='));
assert(!JSON.stringify(untracked).includes('before'));
""",
    )


def test_audit_config_delete_requires_both_reads_to_be_replayed(tmp_path):
    _audit_node(
        tmp_path,
        """
const {trackRequest, trackResponse, requestContext, evaluateRecoveryAndFailures,
  REFRESH_TOKEN_PATH} = await module('recovery');
const {requestRecord} = await module('evidence');
const types = '/admin-api/infra/config/type/page';
const page = '/admin-api/infra/config/page';
function deletion(typeRetry, pageRetry, timing = 'overlap', identity = 'before') {
  const frame = {};
  const calls = [];
  function send(method, route, operation, authorization) {
    const headers = {authorization};
    if (operation !== undefined) headers['x-audit-operation'] = operation;
    const request = {
      url: () => 'http://127.0.0.1:41321' + route, method: () => method,
      frame: () => frame, headers: () => headers, postData: () => null,
    };
    trackRequest(request, 'ui', '配置数据：单条删除与列表更新', true, route);
    return code => {
      const call = requestRecord(method, route, 200, code);
      calls.push(call);
      return trackResponse(request, call);
    };
  }
  const first = send('GET', types, 'types', 'before');
  const readPage = () => send('GET', page, 'list', identity);
  let second;
  if (timing !== 'new') second = readPage();
  first(1004003);
  if (timing === 'serial') second(1004003);
  const refresh = send('POST', REFRESH_TOKEN_PATH, 'refresh', undefined);
  if (timing === 'new') second = readPage();
  if (timing !== 'serial') second(1004003);
  refresh(0).issued = 'after';
  send('GET', types, typeRetry, 'after')(0);
  send('GET', page, pageRetry, 'after')(0);
  send('GET', page, 'select', 'after')(0);
  send('DELETE', '/admin-api/infra/config/delete', 'delete', 'after')(0);
  send('GET', page, 'reload', 'after')(0);
  const failures = evaluateRecoveryAndFailures(calls);
  return {calls, failures};
}
const linked = deletion('retry:types', 'retry:list');
assert.deepEqual(linked.failures, []);
assert.deepEqual(linked.calls.map(call => call.reason),
  ['recovered', 'recovered', 'ok', 'ok', 'ok', 'ok', 'ok', 'ok']);
for (const i of [0, 1]) {
  assert.equal(requestContext.get(linked.calls[i + 3]).retryOf, requestContext.get(linked.calls[i]).id);
}
assert.deepEqual(deletion('retry:types', 'retry:list', 'serial').failures, []);
// 只有已经在途、同一旧身份且有已验证刷新发起方的请求可以共用这次刷新。
for (const denied of [
  deletion('retry:types', 'retry:list', 'new'),
  deletion('retry:types', 'retry:list', 'overlap', 'different'),
]) assert.deepEqual(denied.failures, [denied.calls[1]]);
const unconfirmed = deletion('manual', 'retry:list');
assert.deepEqual(unconfirmed.failures, unconfirmed.calls.slice(0, 2));
// 后续同一页的独立加载、删除后的刷新都不能替代缺失的重放。
const manual = deletion('retry:types', 'manual');
assert.deepEqual(manual.failures, [manual.calls[1]]);
for (const retries of [[undefined, undefined], ['retry:list', 'retry:types']]) {
  const unrelated = deletion(...retries);
  assert.deepEqual(unrelated.failures, unrelated.calls.slice(0, 2));
}
""",
    )


def test_audit_inventory_refresh_and_cache_ownership(tmp_path):
    _audit_node(
        tmp_path,
        """
const {ensureMenus, ensurePageInventory} = await module('page-inventory');
const meta = {auditRunId: 'current', origin: 'https://example.invalid', buildId: 'build'};
let checks = 0;
const api = {work, assert, expectedPrincipal: 'one', stateMeta: () => meta,
  goto: async () => {}, verifyPrincipal: async () => {
    checks++;
    return {menus: [{kind:'page', name:'new', path:'/current'}]};
  }};
const old = [{kind:'page', name:'old', path:'/old'}];
await writeFile(join(work, 'menus.json'), JSON.stringify(old));
const entries = await ensurePageInventory(api, {refresh:true});
assert.equal(checks, 1);
assert(entries.some(entry => entry.path === '/current'));
assert(!entries.some(entry => entry.path === '/old'));
assert.deepEqual(await ensurePageInventory(api), JSON.parse(JSON.stringify(entries)));
for (const read of [ensureMenus, ensurePageInventory]) {
  await assert.rejects(read({...api, expectedPrincipal:'other'}), /principal/);
  for (const key of ['auditRunId', 'origin', 'buildId']) {
    await assert.rejects(read({...api, stateMeta: () => ({...meta, [key]:'other'})}),
      new RegExp(key));
  }
}
await writeFile(join(work, 'page-inventory.json'), JSON.stringify(old));
await assert.rejects(ensurePageInventory(api), /_meta/);
const {readOwnedJson} = await module('evidence');
const spec = join(work,'openapi.json');
const expected = {...meta, apiPort:3210};
await writeFile(spec, JSON.stringify({_meta:expected, paths:{}}));
assert.deepEqual((await readOwnedJson(spec,expected)).paths, {});
for (const key of ['auditRunId','origin','buildId','apiPort']) {
  await assert.rejects(readOwnedJson(spec, {...expected, [key]:'other'}), new RegExp(key));
}
const source = await readFile(new URL('run.mjs',audit),'utf8');
assert(source.includes('readOwnedJson(specPath, specMeta)'));
assert(source.includes('...stateMeta(), apiPort: expectedApiPort'));
""",
    )


def test_audit_exports_require_buttons_before_template(tmp_path):
    _audit_node(
        tmp_path,
        """
const {default: exports, expectedExports} = await module('exports');
const examples = [
  {component:'system/dict/index'},
  {component:'infra/config/index'},
  {component:'system/user/index'},
];
const counts = codes => expectedExports(examples, codes).map(item => item.count);
assert.deepEqual(counts(['system:dict:export','infra:config:export']), [0,2,1]);
assert.throws(() => counts(['*:*:*']), /缺少/);
assert.deepEqual(counts([]), [0,0,0]);
const scheduled = [];
const user = {kind:'page', path:'/system/user', name:'users', component:'system/user/index'};
const buttons = {count: async () => 0, nth: () => ({
  waitFor: async () => {throw Error('导出缺失');}
})};
const api = {assert, work, expectedPrincipal:'one', stateMeta: () => ({auditRunId:'new'}),
  goto: async () => {}, verifyPrincipal: async () => ({
    menus:[user], permissions:['system:user:export'],
  }), page:{locator: () => ({getByRole: () => buttons})},
  test: async name => scheduled.push(name)};
await assert.rejects(exports(api), /导出/);
assert.deepEqual(scheduled, []);
api.verifyPrincipal = async () => ({menus:[user], permissions:[]});
buttons.count = async () => 1;
await assert.rejects(exports(api), /导出按钮数量/);
assert.deepEqual(scheduled, []);
""",
    )


def test_audit_final_status_waits_for_close_and_atomic_replacement(tmp_path):
    tools = Path(__file__).resolve().parents[1] / "tools"
    run = (tools / "frontend-audit/run.mjs").read_text(encoding="utf-8")
    qr = (tools / "qr-login-browser.mjs").read_text(encoding="utf-8")
    assert run.index("closeContextWithTimeout(context") < run.index("await writePhaseResult(")
    assert "if (summary.status === 'failed')" in run and "process.exitCode = 1" in run
    assert qr.index("contexts.map(") < qr.index("atomicWriteJson(resultPath")
    _audit_node(
        tmp_path,
        """
import fs from 'node:fs/promises';
import {syncBuiltinESMExports} from 'node:module';
const {atomicWriteJson, closeContextWithTimeout, writePhaseResult} = await module('evidence');
const target = join(work,'results.json');
await atomicWriteJson(target, {status:'previous'});
const rename = fs.rename;
fs.rename = async (temp, dest) => {
  assert.equal(dest, target);
  assert.deepEqual(JSON.parse(await readFile(temp,'utf8')), {status:'next'});
  throw Error('interrupted');
};
syncBuiltinESMExports();
await assert.rejects(atomicWriteJson(target, {status:'next'}), /interrupted/);
assert.deepEqual(JSON.parse(await readFile(target, 'utf8')), {status:'previous'});
assert.deepEqual(await readdir(work), ['results.json']);
fs.rename = rename;
syncBuiltinESMExports();
const errors = [];
await closeContextWithTimeout({close: async () => {throw Error('PRIVATE_SENTINEL');}}, errors);
assert.deepEqual(errors, [{kind:'context-close'}]);
await atomicWriteJson(join(work, 'phases.ndjson'), {phase:'previous'});
const final = await writePhaseResult(work, work, [{status:'passed'}], errors, {phase:'current',attemptId:'one'});
assert.equal(final.status, 'failed');
assert.equal(final.passed, 0);
assert.deepEqual(JSON.parse(await readFile(target, 'utf8')),
  [{status:'failed', error:'context-close',attemptId:'one'}]);
assert.deepEqual(JSON.parse(await readFile(join(work,'phase-summary.json'),'utf8')), final);
const index = await readFile(join(work,'phases.ndjson'),'utf8');
assert.deepEqual(index.trim().split('\\n').map(line => JSON.parse(line)),
  [{phase:'previous'}, final]);
assert(!index.includes('PRIVATE_SENTINEL'));
""",
    )


def test_audit_qr_cancellation_checks_http_and_protected_page():
    source = (Path(__file__).resolve().parents[1] / "tools/qr-login-browser.mjs").read_text(
        encoding="utf-8"
    )
    auth = source[source.index("async function authData(") : source.index("async function code(")]
    assert auth.index("response.status(), 200") < auth.index("response.json()")
    cancel = source[
        source.index("const { page: nextDesktop }") : source.index("passed('Cancellation")
    ]
    assert cancel.index("nextDesktop.on('response'") < cancel.index("name: '取消登录'")
    assert "qr-login/consume" in cancel and "get-permission-info" in cancel
    assert "getByText('登录已取消，可刷新二维码重新尝试', { exact: true })" in cancel
    assert (
        cancel.index("登录已取消")
        < cancel.index("nextDesktop.reload()")
        < cancel.index("nextDesktop.goto(routeUrl('/profile'))")
        < cancel.index("nextDesktop.waitForURL(")
    )
    assert "getByPlaceholder('请输入用户名'" in cancel
    assert "assert.equal(successfulLogins, 0)" in cancel


_SESSION_STATE = """
const {atomicWriteJson, readOwnedJson, waitWithTimeout} = await module('evidence');
const filename = 'oauth-default-restore.json';
const record = join(work, filename);
const meta = {auditRunId: 'same-run', origin: 'http://127.0.0.1:41321'};
const stateFiles = {
  async readRunState(name, {required = true} = {}) {
    assert.equal(name, filename);
    if (!required && !(await readdir(work)).includes(name)) return null;
    return readOwnedJson(record, meta);
  },
  async writeRunState(name, data) {
    assert.equal(name, filename);
    const saved = {...data, _meta: meta};
    await atomicWriteJson(record, saved);
    return saved;
  },
};
"""


def test_audit_oauth_updates_use_latest_complete_client(tmp_path):
    _audit_node(
        tmp_path,
        _SESSION_STATE
        + """
const {default: contracts} = await module('final-contracts');
const {default: ttl} = await module('session-ttl');
const {default: restore} = await module('session-restore');
const fields = {userType:2, scopes:['scope'], autoApproveScopes:[], authorities:[], resourceIds:[]};
let client = {id:'7', clientId:'default', name:'fixture', logo:'logo',
  status:1, accessTokenValiditySeconds:1800, refreshTokenValiditySeconds:3600,
  redirectUris:['https://example.invalid'], authorizedGrantTypes:['password'],
  description:null, additionalInformation:null, ...fields};
let revision = 0;
let reads = 0;
let writes = 0;
const request = async (url, opts) => {
  const ok = data => ({http:200, body:{code:0, data}});
  if (url.includes('/page?')) return ok({items:[{...client, credentialRevision:99}]});
  if (url.endsWith('/create')) return ok('7');
  if (url.endsWith('/get?id=7')) {
    reads++;
    return ok({...client, credentialRevision:revision});
  }
  assert(url.endsWith('/update'));
  assert.equal(opts.method, 'PUT');
  assert(reads > 0);
  assert.equal(opts.data.credentialRevision, revision);
  for (const key of Object.keys(fields)) assert(Object.hasOwn(opts.data, key), key);
  assert(!Object.hasOwn(opts.data,'secret'));
  if (opts.data.clientId === 'default') {
    for (const [key, value] of Object.entries(fields)) assert.deepEqual(opts.data[key], value);
    client = opts.data;
  }
  writes++;
  revision++;
  return ok(true);
};
const schema = {$ref:'#/components/schemas/Update'};
const api = {work, output:work, server:{origin:'https://example.invalid'}, page:{},
  assert, request, goto:async () => {}, test:async (name,fn) => {
    if (/OAuth|令牌寿命/.test(name)) await fn();
  },
  readOpenApiSpec:async () => ({paths:{
    '/admin-api/system/oauth2/client/update':{put:{requestBody:{content:{'application/json':{schema}}}}}
  }, components:{schemas:{Update:{properties:{...client, credentialRevision:0}}}}}),
  ...stateFiles};
await contracts(api);
await ttl(api);
assert.equal(client.accessTokenValiditySeconds,20);
const confirmed = structuredClone(client);
const saved = await api.readRunState(filename);
revision++;
client = {...client, scopes:[]};
await assert.rejects(restore(api));
assert.equal(writes,2);
assert.deepEqual(client.scopes,[]);
assert((await readdir(work)).includes('oauth-default-restore.json'));
revision--;
for (const change of [{userType:1},{name:'other'},{accessTokenValiditySeconds:60},
  {scopes:null},{resourceIds:undefined},{redirectUris:[null]},{authorizedGrantTypes:['bogus']}]) {
  client = {...confirmed,...change};
  await assert.rejects(restore(api));
  assert.equal(writes,2);
}
client = confirmed;
const pending = structuredClone(saved);
delete pending.confirmed;
await api.writeRunState(filename, pending);
await assert.rejects(restore(api), /缺少已确认的设置版本/);
assert.equal(writes,2);
await api.writeRunState(filename, saved);
const lost = new Error('restore response lost');
await assert.rejects(restore({...api, request: async (path, opts) => {
  const response = await request(path, opts);
  if (opts) throw lost;
  return response;
}}), error => error === lost);
assert.equal(client.accessTokenValiditySeconds,1800);
assert.equal(writes,3);
assert.deepEqual(await api.readRunState(filename), saved);
await restore(api);
assert.equal(writes,3);
assert(!(await readdir(work)).includes(filename));
for (const result of ['conflict','timeout','readback']) {
  const before = writes;
  api.request = async (path,opts) => {
    if (!opts) return request(path,opts);
    if (result === 'conflict') return {http:409,body:{code:409}};
    const ok = await request(path,opts);
    if (result === 'timeout') throw Error('timeout');
    client.name = 'other';
    return ok;
  };
  await assert.rejects(ttl(api));
  const after = writes;
  assert.equal(after, before + Number(result !== 'conflict'));
  api.request = request;
  assert(!Object.hasOwn(await api.readRunState(filename), 'confirmed'));
  await assert.rejects(restore(api), /缺少已确认的设置版本/);
  assert.equal(writes,after);
  await (await import('node:fs/promises')).unlink(record);
  client = {...client,name:'fixture',accessTokenValiditySeconds:1800};
}
""",
    )


_SESSION_CLIENT = (
    _SESSION_STATE
    + """
const {default: shorten} = await module('session-ttl');
const {default: restore} = await module('session-restore');
const client = {
  id: '7', clientId: 'default', name: 'fixture', logo: 'logo', status: 1, userType: 2,
  accessTokenValiditySeconds: 1800, refreshTokenValiditySeconds: 3600, credentialRevision: 1,
  scopes: [], autoApproveScopes: [], authorities: [], resourceIds: [],
  redirectUris: [], authorizedGrantTypes: ['password'],
};
const writes = [];
const api = {
  work, assert, goto: async () => {}, test: async (_, action) => action(),
  ...stateFiles,
  async request(path, options) {
    const ok = data => ({http: 200, body: {code: 0, data}});
    if (path.includes('/page?')) return ok({items: [{id: client.id, clientId: client.clientId}]});
    if (path.endsWith('/get?id=7')) return ok(structuredClone(client));
    assert.equal(path, '/admin-api/system/oauth2/client/update');
    assert.equal(options.method, 'PUT');
    assert.equal(options.data.credentialRevision, client.credentialRevision);
    Object.assign(client, options.data);
    client.credentialRevision++;
    writes.push([client.accessTokenValiditySeconds, client.credentialRevision]);
    return ok(true);
  },
};
"""
)


@pytest.mark.parametrize("pause", ["page", "confirmed", "restoring", "deleted"])
def test_audit_session_lifetime_excludes_competing_stages(tmp_path, pause):
    _audit_node(
        tmp_path,
        f"const pause = {json.dumps(pause)};\n"
        + _SESSION_CLIENT
        + """
import fs from 'node:fs/promises';
import {syncBuiltinESMExports} from 'node:module';
const reached = Promise.withResolvers();
const resume = Promise.withResolvers();
const bounded = promise => waitWithTimeout(promise, 3000, '阶段交错等待超时');
async function hold() {
  reached.resolve();
  await bounded(resume.promise);
}
const restoring = pause === 'restoring' || pause === 'deleted';
if (restoring) await bounded(shorten(api));
const first = {
  ...api, output: join(work, 'first'),
  async request(path, options) {
    if (pause === 'page' && path.includes('/page?')) await hold();
    return api.request(path, options);
  },
  async writeRunState(name, data) {
    const saved = await api.writeRunState(name, data);
    if (pause === 'confirmed' && data.confirmed) await hold();
    return saved;
  },
  async readRunState(name, options) {
    const saved = await api.readRunState(name, options);
    if (pause === 'restoring') await hold();
    return saved;
  },
};
const touches = [];
const second = {...api, output: join(work, 'second')};
for (const key of ['goto', 'request', 'readRunState', 'writeRunState']) {
  second[key] = (...args) => {
    touches.push(key);
    return api[key](...args);
  };
}
const unlink = fs.unlink;
if (pause === 'deleted') {
  fs.unlink = async path => {
    await unlink(path);
    if (path === record) await hold();
  };
  syncBuiltinESMExports();
}
const holder = restoring ? restore : shorten;
const contender = pause === 'page' || pause === 'deleted' ? shorten : restore;
const running = Promise.allSettled([holder(first)]);
let competing;
try {
  await bounded(reached.promise);
  [competing] = await bounded(Promise.allSettled([contender(second)]));
} finally {
  resume.resolve();
  fs.unlink = unlink;
  syncBuiltinESMExports();
}
const [finished] = await bounded(running);
assert.equal(finished.status, 'fulfilled');
if (!restoring) await bounded(restore(api));
assert.deepEqual([client.accessTokenValiditySeconds, client.credentialRevision], [1800, 3]);
assert.deepEqual(writes, [[20, 2], [1800, 3]]);
assert.equal(competing.status, 'rejected');
assert.equal(competing.reason.cause, 'state-conflict');
assert.deepEqual(touches, []);
assert.deepEqual(await readdir(work), []);
""",
    )


@pytest.mark.parametrize("after_writes", [0, 1, 2])
def test_audit_session_lifetime_leaves_replaced_record_untouched(tmp_path, after_writes):
    _audit_node(
        tmp_path,
        f"const at = {after_writes};\n"
        + _SESSION_CLIENT
        + """
const other = {_meta: meta, originalAccessTokenValiditySeconds: 2400};
if (at === 2) await shorten(api);
const stage = at === 2 ? restore : shorten;
await assert.rejects(stage({
  ...api,
  async request(path, options) {
    const response = await api.request(path, options);
    if (path.endsWith('/get?id=7') && writes.length === at) await atomicWriteJson(record, other);
    return response;
  },
}), {cause: 'state-conflict'});
assert.equal(writes.length, at);
assert.deepEqual(await api.readRunState(filename), other);
assert.deepEqual(await readdir(work), [filename]);
""",
    )


def test_audit_session_lifetime_does_not_reclaim_another_owner(tmp_path):
    _audit_node(
        tmp_path,
        _SESSION_CLIENT
        + """
const lock = join(work, 'oauth-default-restore.lock');
const operationError = new Error('page failed');
await assert.rejects(shorten({
  ...api,
  async request() {
    await atomicWriteJson(lock, {owner: 'another-holder'});
    throw operationError;
  },
}), error => {
  assert(error instanceof AggregateError);
  assert.equal(error.errors[0], operationError);
  assert.equal(error.errors[1].cause, 'state-conflict');
  return true;
});
for (const stage of [shorten, restore]) {
  await assert.rejects(stage(api), {cause: 'state-conflict'});
  assert.deepEqual(JSON.parse(await readFile(lock, 'utf8')), {owner: 'another-holder'});
}
assert.deepEqual(writes, []);
assert.deepEqual(await readdir(work), ['oauth-default-restore.lock']);
""",
    )


def test_audit_session_lifetime_keeps_pending_on_failed_confirmation(tmp_path):
    _audit_node(
        tmp_path,
        _SESSION_CLIENT
        + """
const failedWrite = new Error('confirmation failed');
await assert.rejects(shorten({
  ...api,
  async writeRunState(name, data) {
    if (data.confirmed) throw failedWrite;
    return api.writeRunState(name, data);
  },
}), error => error === failedWrite);
const pending = await api.readRunState(filename);
assert.equal(pending.originalAccessTokenValiditySeconds, 1800);
assert.equal(pending.revision, 1);
assert(!Object.hasOwn(pending, 'confirmed'));
await assert.rejects(restore(api), /缺少已确认的设置版本/);
await assert.rejects(shorten(api));
assert.deepEqual(writes, [[20, 2]]);
assert.deepEqual(await api.readRunState(filename), pending);
assert.deepEqual(await readdir(work), [filename]);
""",
    )


def test_audit_negative_rejects_http_error_and_extra_business_failure(tmp_path):
    _audit_node(
        tmp_path,
        """
const {evaluateRecoveryAndFailures: evaluate} = await module('recovery');
const {requestRecord} = await module('evidence');
const failures = [requestRecord('GET','/admin-api/test',500,401),
                  requestRecord('GET','/admin-api/other',200,401)];
assert.deepEqual(evaluate(failures,[401]),failures);
""",
    )


def test_audit_index_failure_invalidates_passed_summary(tmp_path):
    _audit_node(
        tmp_path,
        """
const {writePhaseResult, beginPhase, readPhaseResult} = await module('evidence');
import fs from 'node:fs/promises';
import {syncBuiltinESMExports} from 'node:module';
const old = await beginPhase(work);
const final = await writePhaseResult(work,work,[{status:'passed'}],[],{
  phase:'sample',evidencePhase:'sample',attemptId:old});
assert.equal((await readPhaseResult(work,work,old)).status,'passed');
const prior = await readFile(join(work,'phases.ndjson'),'utf8');
const retry = await beginPhase(work);
assert.notEqual(old,retry);
await assert.rejects(readPhaseResult(work,work,old));
await assert.rejects(readPhaseResult(work,work,retry));
const rename = fs.rename;
for (const file of ['results.json','phase-summary.json']) {
  const id = await beginPhase(work);
  fs.rename = async (temp,destination) => {
    if(destination === join(work,file)) throw Error('interrupted');
    return rename(temp,destination);
  };
  syncBuiltinESMExports();
  const submit = writePhaseResult(work,work,[{status:'passed'}],[],{
    phase:'sample',evidencePhase:'sample',attemptId:id});
  if(file==='results.json') assert.equal((await submit).status,'failed');
  else await assert.rejects(submit);
  await assert.rejects(readPhaseResult(work,work,id));
  fs.rename = rename;
  syncBuiltinESMExports();
}
const attemptId = await beginPhase(work);
await writeFile(join(work,'phases.ndjson.tmp'),'busy');
await assert.rejects(writePhaseResult(work,work,[{status:'passed'}],[],{phase:'sample', evidencePhase:'sample', attemptId}));
await assert.rejects(readPhaseResult(work,work,attemptId));
assert((await readFile(join(work,'phases.ndjson'),'utf8')).startsWith(prior));
if ((await readdir(work)).includes('phase-summary.json')) {
  assert.notEqual(JSON.parse(await readFile(join(work,'phase-summary.json'))).status,'passed');
}
""",
    )


def test_audit_codegen_does_not_collect_page_or_exception_text():
    source = (Path(__file__).resolve().parents[1] / "tools/codegen-browser.mjs").read_text("utf-8")
    for forbidden in (
        ".stack",
        ".message",
        "ariaSnapshot(",
        ".screenshot(",
        ".saveAs(",
    ):
        assert forbidden not in source


def test_audit_actor_observes_page_errors_and_network_before_login():
    source = (
        Path(__file__).resolve().parents[1] / "tools/frontend-audit/auth-roles.mjs"
    ).read_text("utf-8")
    setup = source[
        source.index("await actorContext.newPage()") : source.index("async function login(")
    ]
    assert "observeActor" in setup
    assert "await Promise.allSettled([...pending])" not in source


def test_audit_qr_requires_trusted_host_binding_before_launch():
    source = (Path(__file__).resolve().parents[1] / "tools/qr-login-browser.mjs").read_text("utf-8")
    assert "server.binding" in source[: source.index("chromium.launch")]
    assert "for (const live of [directBinding, siteBinding])" in source
    assert "rejectedQr(desktop, 'consume', firstCode, 1_002_000_014)" in source
    assert "rejectedQr(nextDesktop, 'consume', nextCode, 1_002_000_017)" in source
    assert "rejectedQr(nextDesktop, 'consume', expiringCode, 1_002_000_014)" in source
    assert "rejectedQr(desktop, 'poll', firstCode, 1_004_008" in source


def test_audit_probe_is_bound_once_to_exact_request(tmp_path):
    _audit_node(
        tmp_path,
        """
const {trackRequest,trackResponse,beginProbe,assertProbeResponse,
  evaluateRecoveryAndFailures:evaluate} = await module('recovery');
const {requestRecord} = await module('evidence');
const path = '/admin-api/system/user/page';
const url = 'https://example.invalid' + path;
const frame = {};
function issue(marker, pathSuffix='', verb='GET', http=200, code=1004001) {
  const request = {method:()=>verb, url:()=>url+pathSuffix, postData:()=>null, frame:()=>frame,
    headers:()=>({'x-audit-probe': marker})};
  const source = trackRequest(request,'ui','case',true,path+pathSuffix);
  const record = requestRecord(verb,path+pathSuffix,http,code);
  trackResponse(request,record);
  return {record,source};
}
const probe = () => beginProbe('browser-api-anonymous','GET',url,1004001);
const marker = probe();
const ui = issue(undefined);
const wrong = issue(marker,'/extra');
const verb = issue(marker,'','POST');
const right = issue(marker);
const extra = issue(marker);
assert.equal(ui.source,'ui');
assert.equal(right.source,'browser-api-anonymous');
assert.equal(extra.source,'ui');
assert.equal(evaluate([right.record,right.record]).length,1);
assert.deepEqual(evaluate([ui,wrong,verb,right,extra].map(item=>item.record)),
  [ui,wrong,verb,extra].map(item=>item.record));
for (const [http,code] of [[500,1004001],[302,1004001],[200,500],[200,0]]) {
  assert.equal(evaluate([issue(probe(),'','GET',http,code).record]).length,1);
  assert.throws(()=>assertProbeResponse(http,{code},1004001));
}
assertProbeResponse(200,{code:1004001},1004001);
assert.throws(()=>assertProbeResponse(500,{code:0},0));
""",
    )


def test_audit_actor_fails_for_errors_pending_requests_and_late_buttons(tmp_path):
    _audit_node(
        tmp_path,
        """
import {EventEmitter} from 'node:events';
const {observeActor} = await module('recovery');
const {checkReadonlyUser} = await module('auth-roles');
const origin = 'http://127.0.0.1:41321';
async function setup() {
  const page = new EventEmitter();
  page.waitForTimeout = async () => {};
  page.route=async()=>{};
  page.addInitScript=async()=>{};
  const audit = await observeActor(page,path=>path,origin);
  const request = {url:()=> origin+'/admin-api/system/user/page',
    method:()=> 'GET', frame:()=>page, headers:()=>({}), postData:()=>null};
  const reply = {url:request.url, request:()=>request, status:()=>200,
    headers:()=>({'content-type':'application/json'}),text:async ()=>'{"code":500}'};
  return {page, request, reply, audit};
}
for (const event of ['pageerror', 'requestfailed','response','pending']) {
  const {page,request,reply,audit} = await setup();
  if (event === 'pageerror') page.emit(event,new Error('PRIVATE_SENTINEL'));
  else {
    page.emit('request',request);
    if (event === 'requestfailed') page.emit(event,request);
    else {
      if (event === 'pending') reply.text = ()=>new Promise(()=>{});
      page.emit('response',reply);
      page.emit('requestfinished',request);
    }
  }
  await assert.rejects(audit.check(60),event==='pending' ? /超时/ : /失败/);
  assert(!JSON.stringify(audit).includes('PRIVATE_SENTINEL'));
}
const {page,audit:observer} = await setup();
let ready = false;
page.locator = selector=>({first:()=>({waitFor:async()=>{
  assert(selector.includes('rowid="7"')); ready=true;
}})});
page.getByRole=()=>({count:async()=>Number(ready)});
await assert.rejects(checkReadonlyUser(page,observer,'7',assert),{code:'ERR_ASSERTION'});
page.getByRole=()=>({count:async()=>0});
await checkReadonlyUser(page,observer,'7',assert);
const {default:run} = await module('auth-roles');
const cleanup = [];
const actor = new EventEmitter();
actor.setDefaultTimeout=()=>{};
actor.waitForTimeout=async()=>{};
actor.route=async()=>{};
actor.addInitScript=async()=>{};
const browser={newContext:async()=>({newPage:async()=>actor,
  close:async()=>{throw Error('PRIVATE_SENTINEL');}})};
await assert.rejects(run({assert,output:work,server:{origin},context:{browser:()=>browser},
  matchesFilter:()=>true,goto:async()=>{},actorFailure:error=>cleanup.push(error),
  request:async path=>{
    if (path.endsWith('/role/create')) return {body:{code:0,data:'7'}};
    if (path.includes('/delete')) throw Error('PRIVATE_SENTINEL');
    throw Error('primary');
  }}),/primary/);
assert(cleanup.includes('actor-close'));
assert(cleanup.some(reason=>reason.includes('角色')));
assert(!JSON.stringify(cleanup).includes('PRIVATE_SENTINEL'));
""",
    )


def test_audit_download_rejects_forged_payload_before_evidence(tmp_path):
    import base64
    import io
    import zipfile

    import openpyxl

    book = openpyxl.Workbook()
    book.active.append(["用户账号", "用户昵称", "部门编号", "用户邮箱", "手机号码", "性别", "状态"])
    book.active.append(["PRIVATE_SENTINEL"])
    book.create_sheet("PRIVATE_SENTINEL")
    xlsx = io.BytesIO()
    book.save(xlsx)
    book.close()
    archive = io.BytesIO()
    with zipfile.ZipFile(archive, "w") as target:
        target.writestr("index.ts", "export {}")

    forged_book = io.BytesIO()
    with zipfile.ZipFile(forged_book, "w") as target:
        target.writestr("[Content_Types].xml", "<types/>")
        target.writestr("xl/workbook.xml", '<workbook xmlns="fake"/>')
        target.writestr("xl/worksheets/sheet1.xml", "PRIVATE_SENTINEL" * 100)
    output = _audit_node(
        tmp_path,
        f"""
const server = {{pythonExecutable:{json.dumps(sys.executable)}}};
const spoof = Buffer.from('{base64.b64encode(forged_book.getvalue()).decode()}','base64');
const book = Buffer.from('{base64.b64encode(xlsx.getvalue()).decode()}','base64');
const zip = Buffer.from('{base64.b64encode(archive.getvalue()).decode()}','base64');
"""
        + r"""
import {Readable} from 'node:stream';
const {validatePayload,verifyDownload,downloadKind,logoBytes,fileBytes} = await module('downloads');
validatePayload(server,'file',200,'image/png',logoBytes);
validatePayload(server,'file',200,'text/plain',fileBytes);
const {failureReason} = await module('evidence');
const marker = 'PRIVATE_SENTINEL';
const type = 'application/vnd.openxmlformats-officedocument.spreadsheetml.sheet';
const fakeZip = Buffer.from('PK\x03\x04'+marker.repeat(100));
const data = Buffer.from(JSON.stringify({code:500,message:marker}));
assert.equal(downloadKind('/admin-api/other'),undefined);
validatePayload(server,'xlsx',200,type,book);
validatePayload(server,'zip',200,'application/zip',zip);
const fakePng = Buffer.concat([Buffer.from('89504e470d0a1a0a','hex'),data,Buffer.from('49454e44ae426082','hex')]);
assert.throws(()=>validatePayload(server,'file',200,'image/png',fakePng));
assert.throws(()=>validatePayload(server,'xlsx',200,type,spoof));
for (const [http,media,bytes] of [[500,type,book],[200,'application/json',data],
 [200,'text/html',Buffer.from(marker)],[200,type,data],[200,type,fakeZip],[200,type,zip]]) {
  assert.throws(()=>validatePayload(server,'xlsx',http,media,bytes));
}
let removed = false;
const page = {url:()=> 'https://example.invalid/?q='+marker,
  waitForResponse:async predicate => {
    const response={request:()=>({method:()=> 'GET'}),
      url:()=> 'https://example.invalid/admin-api/infra/codegen/download?q='+marker,
      headers:()=>({'content-type':'application/zip'}),status:()=>200};
    assert(predicate(response));
    return response;
  },
  waitForEvent:async()=>({failure:async()=>null, createReadStream:async()=>Readable.from([fakeZip]),
    delete:async()=>{removed=true;}})};
await assert.rejects(verifyDownload(page,server,'zip',async()=>{}),error=>{
  console.log(failureReason(error));
  return true;
});
assert(removed);
removed = false;
page.waitForResponse = async()=>{throw new Error(marker);};
await assert.rejects(verifyDownload(page,server,'zip',async()=>{}),/未收到匹配的下载响应/);
assert(removed);
assert.deepEqual(await readdir(work),[]);
const {prepareUserImportFixtures} = await module('user-import-fixtures');
await prepareUserImportFixtures({assert, server:{...server,auditRunId:'run'},work,
  binary:async()=>book},{scope:'test'});
assert(!(await readdir(work)).includes('user-import-template.xlsx'));
""",
    )
    assert "PRIVATE_SENTINEL" not in output
    assert len(list(tmp_path.glob("*.xlsx"))) == 3
    for fixture in tmp_path.glob("*.xlsx"):
        with zipfile.ZipFile(fixture) as generated:
            assert all(
                b"PRIVATE_SENTINEL" not in generated.read(name) for name in generated.namelist()
            )


def test_audit_log_export_denominator_and_missing_log_button(tmp_path):
    _audit_node(
        tmp_path,
        """
const {expectedExports,default:run} = await module('exports');
const components = [
 'system/user','system/role','system/post','system/dict','system/mail/account',
 'system/mail/template','system/mail/log','system/sms/template','system/sms/log',
 'system/loginlog','system/operatelog','infra/config','infra/job','infra/mq',
 'infra/dataSourceConfig','infra/apiAccessLog','infra/apiErrorLog',
];
const pages=components.map(name=>({kind:'page',name,component:name+'/index',path:'/'+name}));
const all=expectedExports(pages,['*:*:*']);
assert.equal(all.reduce((sum,item)=>sum+item.count,0),21);
assert.equal(new Set(all.flatMap(item=>item.endpoints)).size,21);
assert.deepEqual(all.filter(t=>t.label).map(t=>t.label),['执行日志','消费日志']);
for (const page of pages) {
  assert.throws(()=>expectedExports(pages.filter(other=>other!==page),['*:*:*']),/缺少/);
}
const mq = pages.find(entry=>entry.name==='infra/mq');
const excluded = [];
const partial = expectedExports([mq],['infra:mq:log:export'],excluded);
assert.equal(partial.reduce((sum,item)=>sum+item.count,0),0);
assert(excluded.some(item=>item.reason==='log-query'));
let log = false;
const main = {getByRole:(_role,{name})=>name==='消费日志'
  ? {first:()=>({click:async()=>{log=true;}})}
  : {count:async()=>0,nth:()=>({waitFor:async()=>{throw Error('missing-log-export');}})}};
const api={assert,work,output:work,goto:async()=>{},settle:async()=>{},expectedPrincipal:'one',
  stateMeta:()=>({auditRunId:'run'}),verifyPrincipal:async()=>({menus:[mq],
    permissions:['infra:mq:log:query','infra:mq:log:export']}),
  page:{locator:()=>main,waitForURL:async match=>assert(match({hash:'#/infra/mq/log'}))}};
await assert.rejects(run(api),/missing-log-export/);
assert(log);
""",
    )


def test_audit_qr_both_live_endpoints_must_match_host(tmp_path):
    _audit_node(
        tmp_path,
        """
const {verifyQrBinding} = await module('evidence');
const expected={instanceToken:'instance',resourceRunId:'resource',buildId:'build',
  database:'db',redisRunId:'redis',resourceRoot:work,mysqlPort:1,redisPort:2,redisDb:0};
const live={...expected,lockHeld:true};
const check=(first,second)=>{
  for (const binding of [first,second]) verifyQrBinding(expected,binding,path=>path.toLowerCase());
};
check(live,live);
for (const key of Object.keys(expected)) {
  const missing={...live}; delete missing[key];
  assert.throws(()=>check(live,missing));
  const other={...live,[key]:live[key]+'x'};
  assert.throws(()=>check(other,other));
  assert.throws(()=>check(live,other));
}
assert.throws(()=>check(live,{...live,lockHeld:false}));
assert.throws(()=>verifyQrBinding(undefined,live,path=>path));
""",
    )


def test_audit_codegen_failure_with_cleanup_only_emits_controlled_fields(tmp_path):
    output = _audit_node(
        tmp_path,
        """
import {randomUUID} from 'node:crypto';
import {EventEmitter} from 'node:events';
const source=await readFile(new URL('../codegen-browser.mjs',audit),'utf8');
const evidence=await module('evidence');
const marker='PRIVATE_SENTINEL';
const page=new EventEmitter();
const fail=async()=>{throw Error(marker);};
page.setDefaultTimeout=()=>{};
page.screenshot=fail;
page.locator=()=>({ariaSnapshot:async()=>marker});
page.isClosed=()=>false;
page.unrouteAll=fail;
page.route=async (_pattern,fn)=>{
  await fn({request:()=>({method:()=> 'GET',headers:()=>({}),
    url:()=> 'https://example.invalid/admin-api/infra/codegen/detail?key='+marker}),
    fetch:async()=>({status:()=>200,headers:()=>({'content-type':'application/json'}),
      json:async()=>({code:500,message:marker,traceId:marker})}),
    fulfill:async()=>{},abort:fail});
};
page.goto=async()=>{page.emit('pageerror',Error(marker));throw Error(marker);};
const chromium={launchPersistentContext:async()=>({pages:()=>[page],close:fail})};
const run = Object.getPrototypeOf(async()=>{}).constructor;
const env={...evidence,work,assert,join,chromium,randomUUID,port:1,runId:'run',
  donePath:join(work,'browser-done.json'),frontendOrigin:'https://example.invalid',entryPath:'/'};
await new run(...Object.keys(env),source.slice(source.indexOf('const errors = [];')))(...Object.values(env));
assert.equal(process.exitCode,1);
process.exitCode=0;
const result=JSON.parse(await readFile(join(work,'browser-result.json')));
const done=JSON.parse(await readFile(join(work,'browser-done.json')));
assert.equal(result.success,false);
assert.equal(done.success,false);
assert.equal(result.attemptId,done.attemptId);
assert.equal(result.requests[0].route,'/admin-api/infra/codegen/detail');
assert.equal(result.requests[0].code,500);
assert.deepEqual(result.cleanupErrors,[{kind:'unroute'},{kind:'context-close'}]);
assert.deepEqual(result.errors,['page-error']);
""",
    )
    assert "PRIVATE_SENTINEL" not in output
    assert sorted(p.name for p in tmp_path.iterdir()) == [
        "browser-done.json",
        "browser-result.json",
    ]
    assert all(b"PRIVATE_SENTINEL" not in p.read_bytes() for p in tmp_path.iterdir())


def test_audit_codegen_rejects_unsafe_startup_without_echoing_input(tmp_path):
    script = Path(__file__).resolve().parents[1] / "tools/codegen-browser.mjs"
    marker = "PRIVATE_SENTINEL"
    for index, (origin, reason) in enumerate(
        [
            (f"http://localhost/?q={marker}", "查询串"),
            (f"http://{marker}@localhost/", "用户信息"),
            (marker, "origin"),
            (None, "JSON"),
        ]
    ):
        work = tmp_path / "Temp" / str(index)
        work.mkdir(parents=True)
        raw = json.dumps({"runId": "run", "frontendOrigin": origin, "port": 12345})
        (work / "browser-server.json").write_text(raw if origin else marker, encoding="utf-8")
        env = {**os.environ, "DUSHAN_CODEGEN_WORKDIR": str(work), "PLAYWRIGHT_ENTRY": ""}
        env.pop("DUSHAN_CODEGEN_ORIGIN", None)
        result = subprocess.run(
            ["node", str(script)],
            cwd=tmp_path,
            env=env,
            capture_output=True,
            text=True,
            encoding="utf-8",
            timeout=10,
        )
        assert result.returncode != 0
        assert marker not in result.stdout + result.stderr
        assert reason in result.stderr
        assert [p.name for p in work.iterdir()] == ["browser-server.json"]
