import asyncio
import math

from sqlalchemy.ext.asyncio import AsyncSession

from framework.common.exception.exceptions.configuration_exception import ConfigurationException
from framework.starter_database.definitions.constants.database_error_codes import DatabaseErrorCodes
from framework.starter_database.exception.database_error_translator import DatabaseErrorTranslator
from framework.starter_database.exception.database_exception import DatabaseException
from framework.starter_database.session.managed_result import ManagedResult
from framework.starter_database.session.managed_session import ManagedSession


class ManagedAsyncSession(AsyncSession):
    """SQLAlchemy 异步会话的受管入口，统一约束语句执行时限并保留查询、ORM 与流式读取。"""

    sync_session_class = ManagedSession

    @staticmethod
    def _validate_timeout(value: float, label: str) -> float:
        if (
            isinstance(value, bool)
            or not isinstance(value, (int, float))
            or not math.isfinite(value)
            or value <= 0
        ):
            raise ConfigurationException(msg=f"数据库{label}时限必须为有限正数")
        return float(value)

    def __init__(
        self,
        *args,
        statement_timeout_seconds: float,
        cleanup_timeout_seconds: float,
        **kwargs,
    ):
        if kwargs.get("binds") or "sync_session_class" in kwargs:
            raise DatabaseException(error_code=DatabaseErrorCodes.OPERATION_FORBIDDEN)
        self._statement_timeout_seconds = self._validate_timeout(statement_timeout_seconds, "语句")
        self._cleanup_timeout_seconds = self._validate_timeout(cleanup_timeout_seconds, "收尾")
        self._timed_out = False
        super().__init__(*args, **kwargs)

    @property
    def sync_session(self):
        return self._managed_sync_session

    @sync_session.setter
    def sync_session(self, value):
        if not isinstance(value, ManagedSession) or "_managed_sync_session" in vars(self):
            raise DatabaseException(error_code=DatabaseErrorCodes.OPERATION_FORBIDDEN)
        self._managed_sync_session = value

    @property
    def binds(self):
        raise DatabaseException(error_code=DatabaseErrorCodes.OPERATION_FORBIDDEN)

    @binds.setter
    def binds(self, value):
        if value:
            raise DatabaseException(error_code=DatabaseErrorCodes.OPERATION_FORBIDDEN)

    @property
    def bind(self):
        raise DatabaseException(error_code=DatabaseErrorCodes.OPERATION_FORBIDDEN)

    @bind.setter
    def bind(self, value):
        pass

    def get_bind(self, *args, **kwargs):
        raise DatabaseException(error_code=DatabaseErrorCodes.OPERATION_FORBIDDEN)

    async def connection(self, *args, **kwargs):
        raise DatabaseException(error_code=DatabaseErrorCodes.OPERATION_FORBIDDEN)

    async def _run_statement_bounded(self, operation, *, phase: str):
        try:
            async with asyncio.timeout(self._statement_timeout_seconds):
                return await operation()
        except TimeoutError:
            self._timed_out = True
            raise DatabaseErrorTranslator.translate_timeout(
                dialect=self.sync_session._engine_bind.dialect, phase=phase
            ) from None

    async def execute(self, *args, **kwargs):
        with ManagedResult.adaptation():
            return await self._run_statement_bounded(
                lambda: super(ManagedAsyncSession, self).execute(*args, **kwargs),
                phase="execute",
            )

    async def scalar(self, *args, **kwargs):
        with ManagedResult.adaptation():
            return await self._run_statement_bounded(
                lambda: super(ManagedAsyncSession, self).scalar(*args, **kwargs),
                phase="execute",
            )

    async def stream(self, *args, **kwargs):
        with ManagedResult.adaptation():
            return await self._run_statement_bounded(
                lambda: super(ManagedAsyncSession, self).stream(*args, **kwargs),
                phase="execute",
            )

    async def get(self, *args, **kwargs):
        return await self._run_statement_bounded(
            lambda: super(ManagedAsyncSession, self).get(*args, **kwargs),
            phase="execute",
        )

    async def get_one(self, *args, **kwargs):
        return await self._run_statement_bounded(
            lambda: super(ManagedAsyncSession, self).get_one(*args, **kwargs),
            phase="execute",
        )

    async def merge(self, *args, **kwargs):
        return await self._run_statement_bounded(
            lambda: super(ManagedAsyncSession, self).merge(*args, **kwargs),
            phase="execute",
        )

    async def delete(self, *args, **kwargs):
        return await self._run_statement_bounded(
            lambda: super(ManagedAsyncSession, self).delete(*args, **kwargs),
            phase="execute",
        )

    async def refresh(self, *args, **kwargs):
        return await self._run_statement_bounded(
            lambda: super(ManagedAsyncSession, self).refresh(*args, **kwargs),
            phase="execute",
        )

    async def flush(self, *args, **kwargs):
        return await self._run_statement_bounded(
            lambda: super(ManagedAsyncSession, self).flush(*args, **kwargs),
            phase="flush",
        )
