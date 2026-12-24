import asyncio
import json
import os
import subprocess
import sys
from datetime import datetime, timezone
from pathlib import Path
from uuid import uuid4

from sqlalchemy.engine import make_url

from framework.common.exception import (
    IllegalArgumentException,
)
from framework.common.utils import CleanupUtils
from framework.starter_database.public import (
    DatabaseSettings,
)
from framework.starter_di.public import (
    Inject,
)
from framework.starter_job.public import (
    JobHandler,
    job,
)
from module_infra.config.infra_backup_settings import InfraBackupSettings
from module_infra.job.data_source.database_backup_parameters import DatabaseBackupParameters
from module_infra.service.data_source.data_source_runtime_service import (
    DataSourceRuntimeService,
)


@job(
    key="infra.database.backup",
    parameters=DatabaseBackupParameters,
    source="module_infra",
    capability="infra.database.backup",
)
class DatabaseBackupJob(JobHandler):
    settings: InfraBackupSettings = Inject()
    database_settings: DatabaseSettings = Inject()
    runtime_sources: DataSourceRuntimeService = Inject()

    async def execute(self, parameters, context):
        if not self.settings.enabled:
            raise IllegalArgumentException(msg="数据库备份未启用")
        all_sources = (
            *self.database_settings.sources,
            *await self.runtime_sources.load_sources(),
        )
        matched = [source for source in all_sources if source.name == self.settings.data_source]
        if not matched:
            raise IllegalArgumentException(msg="未找到指定的备份数据源")
        if len(matched) > 1:
            raise IllegalArgumentException(msg="备份数据源名称不唯一")
        url = make_url(matched[0].url.get_secret_value())
        if url.get_backend_name() not in {"mysql", "mariadb"}:
            raise IllegalArgumentException(msg="此备份处理器要求 MySQL 协议的数据源")
        if url.query:
            unsupported = set(url.query) - {"charset"}
            if unsupported:
                raise IllegalArgumentException(msg="备份连接参数必须由部署配置显式提供")
        if not url.host or not url.host.strip():
            raise IllegalArgumentException(msg="备份数据源缺少主机地址")
        port = 3306 if url.port is None else url.port
        if isinstance(port, bool) or port <= 0 or port > 65535:
            raise IllegalArgumentException(msg="备份数据源端口无效")
        if not url.database or not url.database.strip():
            raise IllegalArgumentException(msg="备份数据源缺少数据库名称")
        if not url.username or not url.username.strip():
            raise IllegalArgumentException(msg="备份数据源缺少认证用户名")
        cwd = Path.cwd().resolve()
        temporary = cwd / "Temp" / "infra-backup" / uuid4().hex
        temporary.mkdir(parents=True)
        credential = temporary / "client.cnf"
        try:
            # MySQL option file 支持双引号与反斜线转义；不把密码放进 argv 或日志。
            # 无密码连接显式省略 password 项，避免用空串兜底掩盖缺失认证配置。
            values = {
                "host": url.host,
                "port": str(port),
                "user": url.username,
            }
            if url.password is not None:
                values["password"] = url.password
            credential.write_text(
                "[client]\n"
                + "".join(
                    key + "=" + json.dumps(value, ensure_ascii=False) + "\n"
                    for key, value in values.items()
                ),
                encoding="utf-8",
            )
            directory = Path(self.settings.output_directory).resolve()
            directory.mkdir(parents=True, exist_ok=True)
            backup_stem = (
                "backup-"
                + datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%SZ")
                + "-"
                + uuid4().hex[:12]
            )
            target = directory / f"{backup_stem}.sql"
            staging = directory / f".{backup_stem}.part"
            arguments = [
                self.settings.executable,
                "--defaults-file=" + str(credential),
                "--no-login-paths",
                "--single-transaction",
                "--set-gtid-purged=OFF",
                "--routines",
                "--triggers",
                "--events",
            ]
            arguments.extend(["--databases", "--", url.database])
            environment = dict(
                os.environ, **{key: str(temporary) for key in ("TEMP", "TMP", "TMPDIR")}
            )
            try:
                with staging.open("xb") as output:
                    process = await asyncio.create_subprocess_exec(
                        *arguments,
                        cwd=cwd,
                        env=environment,
                        stdout=output,
                        stderr=asyncio.subprocess.PIPE,
                        creationflags=subprocess.CREATE_NO_WINDOW if sys.platform == "win32" else 0,
                    )
                    try:
                        await asyncio.wait_for(process.communicate(), self.settings.timeout_seconds)
                    except BaseException:
                        if process.returncode is None:
                            process.kill()
                        await CleanupUtils.run_cancellation_safe_cleanup(
                            process.wait, "备份进程回收"
                        )
                        raise
                    if process.returncode != 0:
                        raise OSError("mysqldump 退出码: " + str(process.returncode))
                    output.flush()
                    os.fsync(output.fileno())
                if staging.stat().st_size == 0:
                    raise OSError("数据库备份为空")
                os.replace(staging, target)
                return str(target)
            except BaseException:
                # 保留失败暂存产物用于调查，且绝不以 .sql 结尾，避免被当作有效备份。
                if staging.exists():
                    staging.replace(directory / f"{backup_stem}.failed")
                raise
        finally:
            credential.unlink(missing_ok=True)
