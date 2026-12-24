import re
from collections.abc import Mapping

from framework.starter_config.provider.bootstrap_config_error import BootstrapConfigError
from framework.starter_database.config.database_settings import DatabaseSettings
from server.config.application_settings import ApplicationSettings
from server.enums.server_engine_enum import ServerEngineEnum


class WorkerCountGuard:
    """统一两套 HTTP 启动器与宿主装配的实际并发进程数及发号进程约束。"""

    RUNTIME_WORKERS_ENV = "DUSHAN_SERVER_WORKERS"

    @staticmethod
    def resolve(workers: int, reload: bool) -> int:
        """确定实际进程数，开启热重载时固定为 1。"""
        if type(workers) is not int or workers < 1:
            raise ValueError("服务器进程数必须大于零")
        return 1 if reload else workers

    @classmethod
    def resolve_engine_workers(
        cls, configuration: ApplicationSettings, engine: ServerEngineEnum
    ) -> int:
        configured = (
            configuration.granian.workers
            if engine is ServerEngineEnum.GRANIAN
            else configuration.uvicorn.workers
        )
        return cls.resolve(configured, configuration.server.reload)

    @classmethod
    def parse_runtime_workers(cls, raw: str) -> int:
        if not isinstance(raw, str) or re.fullmatch(r"[1-9][0-9]*", raw) is None:
            raise BootstrapConfigError(f"环境变量 {cls.RUNTIME_WORKERS_ENV} 必须是正整数")
        return int(raw)

    @classmethod
    def resolve_launcher_workers(
        cls,
        configuration: ApplicationSettings,
        engine: ServerEngineEnum,
        environ: Mapping[str, str],
    ) -> int:
        """父启动器从选定引擎配置计算实际并发数，若外部同时传入运行时并发变量须完全一致。"""
        effective = cls.resolve_engine_workers(configuration, engine)
        if cls.RUNTIME_WORKERS_ENV in environ:
            declared = cls.parse_runtime_workers(environ[cls.RUNTIME_WORKERS_ENV])
            if declared != effective:
                raise BootstrapConfigError(
                    f"环境变量 {cls.RUNTIME_WORKERS_ENV} 与启动器实际并发数不一致"
                )
        return effective

    @classmethod
    def resolve_runtime_workers(
        cls,
        configuration: ApplicationSettings,
        engine: ServerEngineEnum,
        environ: Mapping[str, str],
    ) -> int:
        """子进程与直接 ASGI 入口共享的实际并发数；拒绝非法值、重载冲突与显式变量矛盾。"""
        configured = cls.resolve_engine_workers(configuration, engine)
        if cls.RUNTIME_WORKERS_ENV not in environ:
            return configured
        runtime = cls.parse_runtime_workers(environ[cls.RUNTIME_WORKERS_ENV])
        if configuration.server.reload and runtime != 1:
            raise BootstrapConfigError(
                f"开启 server.reload 时，环境变量 {cls.RUNTIME_WORKERS_ENV} 必须为 1"
            )
        engine_env = f"{engine.value.upper()}_WORKERS"
        if engine_env in environ and configured != runtime:
            raise BootstrapConfigError(
                f"环境变量 {cls.RUNTIME_WORKERS_ENV} 与 {engine_env} 归一后的实际进程数不一致"
            )
        return runtime

    @staticmethod
    def validate_snowflake_workers(settings: DatabaseSettings, effective_workers: int) -> None:
        """同一雪花机器号只允许单发号进程，多实例部署须各自单进程并分配独立机器号。"""
        if type(effective_workers) is not int or effective_workers < 1:
            raise ValueError("服务器进程数必须大于零")
        if settings.enabled and settings.id_strategy == "snowflake" and effective_workers != 1:
            raise BootstrapConfigError(
                f"启用 database snowflake 发号策略时，同一机器号只允许单发号进程"
                f"（当前实际进程数为 {effective_workers}；独立实例部署须使用单进程并分配唯一 snowflake_machine_id）"
            )
