import asyncio

from sqlalchemy import false, inspect, select

from framework.common.utils.cleanup_utils import CleanupUtils
from framework.starter_database.exception.database_error_translator import DatabaseErrorTranslator
from framework.starter_database.query.authentication_condition_builder import (
    AuthenticationConditionBuilder,
)
from framework.starter_database.query.authentication_model_registry import (
    AuthenticationModelRegistry,
)


class AuthenticationReader:
    """给认证仓储绑定有限模型，只返回主库查询值。

    不交付 Session/Connection，不修改普通查询策略，也不建立可向后泄漏的豁免帧。
    业务在构造时显式列出认证所需模型；客户端不能控制模型白名单。
    """

    def __init__(self, database, models):
        self.database = database
        self.builder = AuthenticationConditionBuilder(AuthenticationModelRegistry(models))

    @staticmethod
    def prepare(models, statement):
        """固定投影只校验、改写一次。每次执行独立绑定参数、借主库连接，不保留身份与结果。"""
        builder = AuthenticationConditionBuilder(AuthenticationModelRegistry(models))
        filtered = builder.select(statement, orm=False)

        async def read(database, **parameters):
            return await AuthenticationReader._read_primary(database, filtered, parameters)

        return read

    async def read(self, statement):
        """校验并过滤所有主表、别名与子查询；结果已缓冲，连接在返回前关闭。"""
        statement = self.builder.select(statement, orm=False)
        return await self._read_primary(self.database, statement)

    @classmethod
    async def token_exists(
        cls, database, token_model, *, token_digest, application_id, domain
    ) -> bool:
        """按完整令牌定位键验证存在性；模型由服务端声明，不开放任意查询。"""
        registry = AuthenticationModelRegistry((token_model,))
        table = registry.require_mapper(inspect(token_model)).table
        rows = await cls._read_primary(
            database,
            select(table.c.id)
            .where(
                table.c.token_digest == token_digest,
                table.c.application_id == application_id,
                table.c.domain == domain,
                table.c.deleted == false(),
            )
            .limit(2),
        )
        if len(rows) > 1:
            raise ValueError("令牌定位键不唯一")
        return bool(rows)

    @staticmethod
    async def _read_primary(database, statement, parameters=None):
        transactions = database._transactions
        with transactions._operation_scope():
            entry = transactions.registry.acquire(readonly=False)
            dialect = entry.engine.dialect
            connection = None
            timed_out = False
            primary = None
            try:
                with DatabaseErrorTranslator.boundary(dialect=dialect, phase="connect"):
                    try:
                        async with asyncio.timeout(entry.cleanup_timeout_seconds):
                            connection = await entry.engine.connect()
                    except TimeoutError:
                        raise DatabaseErrorTranslator.translate_timeout(
                            dialect=dialect, phase="connect"
                        ) from None
                try:
                    async with asyncio.timeout(entry.statement_timeout_seconds):
                        result = await connection.execute(statement, parameters)
                        return result.mappings().all()
                except TimeoutError:
                    timed_out = True
                    raise DatabaseErrorTranslator.translate_timeout(
                        dialect=dialect, phase="execute"
                    ) from None
            except BaseException as error:
                primary = DatabaseErrorTranslator.translate(error, dialect=dialect, phase="execute")
            finally:
                try:
                    if connection is not None:

                        async def finish_connection():
                            if timed_out:
                                with DatabaseErrorTranslator.boundary(
                                    dialect=dialect, phase="close"
                                ):
                                    try:
                                        async with asyncio.timeout(entry.cleanup_timeout_seconds):
                                            await connection.invalidate()
                                            await connection.close()
                                    except TimeoutError:
                                        raise DatabaseErrorTranslator.translate_timeout(
                                            dialect=dialect, phase="close"
                                        ) from None
                                return
                            close_errors: list[BaseException] = []
                            try:
                                async with asyncio.timeout(entry.cleanup_timeout_seconds):
                                    await connection.close()
                            except BaseException as error:
                                close_errors.append(
                                    DatabaseErrorTranslator.translate_timeout(
                                        dialect=dialect, phase="close"
                                    )
                                    if isinstance(error, TimeoutError)
                                    else DatabaseErrorTranslator.translate(
                                        error, dialect=dialect, phase="close"
                                    )
                                )
                            if close_errors:
                                try:
                                    async with asyncio.timeout(entry.cleanup_timeout_seconds):
                                        await connection.invalidate()
                                        await connection.close()
                                except TimeoutError:
                                    close_errors.append(
                                        DatabaseErrorTranslator.translate_timeout(
                                            dialect=dialect, phase="close"
                                        )
                                    )
                                except BaseException as invalidation_error:
                                    close_errors.append(
                                        DatabaseErrorTranslator.translate(
                                            invalidation_error, dialect=dialect, phase="close"
                                        )
                                    )
                                CleanupUtils.raise_collected_cleanup_errors(
                                    "认证连接关闭失败", close_errors
                                )

                        error, cancellation = await CleanupUtils.run_cancellation_safe_cleanup(
                            finish_connection, "认证主库连接关闭"
                        )
                        CleanupUtils.raise_collected_cleanup_errors(
                            "认证连接关闭失败",
                            [] if error is None else [error],
                            primary_error=primary,
                            caller_cancellation=cancellation,
                        )
                    elif primary is not None:
                        raise primary
                finally:
                    entry.release()
