from contextlib import asynccontextmanager

from framework.common.utils.cleanup_utils import CleanupUtils
from framework.starter_ai.public import AiSettings, AiStarter
from server.bootstrap.app_bootstrap_context import AppBootstrapContext


class AiStep:
    """仅在业务模块与部署开关同时开启时装配引擎及其业务扩展。"""

    @staticmethod
    @asynccontextmanager
    async def run(ctx: AppBootstrapContext):
        state = ctx.app.state
        state.ai = None
        configuration = ctx.definitions.configuration
        module_enabled = "ai" in ctx.module_settings.enabled
        enabled = (
            AiSettings in configuration.model_classes
            and configuration.get_config(AiSettings).enabled
        )
        if module_enabled != enabled:
            raise ValueError("AI 部署开关与模块启用清单不一致")
        if not enabled:
            ctx.logger.info("【AiStarter】AI 引擎未启用")
            yield
            return

        application = ctx.definitions.application_context
        if not ctx.scanner_config.enabled or application is None:
            raise ValueError("启用 AI 要求组件扫描与 DI")
        if state.database is None or not state.database.is_ready or state.security is None:
            raise ValueError("启用 AI 要求数据库与安全资源就绪")
        starter = application.container.get(AiStarter)
        primary = None
        try:
            runtime = await starter.open()
            if not runtime.is_ready:
                raise ValueError("AI 引擎尚未就绪")
            state.ai = runtime
            ctx.logger.info("【AiStarter】AI 引擎已就绪")
            yield
        except BaseException as error:
            primary = error
        finally:
            state.ai = None
            error, cancellation = await CleanupUtils.run_cancellation_safe_cleanup(
                starter.close, "应用 AI 资源清理"
            )
            CleanupUtils.raise_collected_cleanup_errors(
                "AI 启停失败",
                [] if error is None else [error],
                primary_error=primary,
                caller_cancellation=cancellation,
            )
