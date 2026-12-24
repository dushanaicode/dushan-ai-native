from contextlib import contextmanager
from contextvars import ContextVar

from framework.starter_database.context.database_execution import DatabaseExecution
from framework.starter_database.definitions.constants.database_error_codes import DatabaseErrorCodes
from framework.starter_database.exception.database_exception import DatabaseException
from framework.starter_di.context.application_context import ApplicationContext
from framework.starter_di.context.execution_binding import ExecutionBinding
from framework.starter_di.context.execution_phase_enum import ExecutionPhaseEnum
from framework.starter_di.definitions.constants.di_error_codes import DiErrorCodes
from framework.starter_di.exception.di_exception import DiException


class DatabaseContext:
    """请求值可供受管子任务使用，作用域退出即失效；Session 另行约束任务归属。"""

    def __init__(self) -> None:
        self._current: ContextVar[DatabaseExecution | None] = ContextVar(
            f"database_execution_{id(self)}", default=None
        )
        self._execution_frames: ContextVar[
            tuple[tuple[ExecutionBinding, DatabaseExecution], ...]
        ] = ContextVar(f"database_di_execution_{id(self)}", default=())
        self._application: ApplicationContext | None = None

    def bind_application(self, application: ApplicationContext) -> None:
        """绑定所属应用，使隔离的 DI 业务执行在未显式建立 scope 时也拥有独立执行帧。"""
        self._application = application

    def _execution_frame(self) -> DatabaseExecution | None:
        if self._application is None:
            return None
        try:
            binding = ApplicationContext.current_execution()
        except DiException as error:
            if error.error_code in {DiErrorCodes.CONTEXT_MISSING, DiErrorCodes.CONTEXT_EXPIRED}:
                return None
            raise
        if (
            binding.application is not self._application
            or binding.phase is not ExecutionPhaseEnum.BUSINESS
        ):
            return None
        frames = self._execution_frames.get()
        for stored_binding, frame in reversed(frames):
            if stored_binding is binding:
                return frame
        active_frames = tuple(
            (stored_binding, frame) for stored_binding, frame in frames if stored_binding.active
        )
        frame = DatabaseExecution(None, None, False)
        if active_frames:
            frame.written = active_frames[-1][1].written
        self._execution_frames.set((*active_frames, (binding, frame)))
        return frame

    def current(self) -> DatabaseExecution | None:
        frame = self._current.get()
        if frame is not None:
            if not frame.active:
                raise DatabaseException(error_code=DatabaseErrorCodes.CONTEXT_MISMATCH)
            return frame
        return self._execution_frame()

    def mark_written(self) -> None:
        """记录当前作用域已写入主库，使同次执行及外层活动业务帧的后续普通读粘主。"""
        frame = self.current()
        if frame is not None:
            frame.written = True
        if self._current.get() is None:
            for binding, exec_frame in self._execution_frames.get():
                if binding.active:
                    exec_frame.written = True

    @contextmanager
    def scope(self, *, account_id=None, datasource=None, include_deleted=False, written=False):
        """为独立请求/任务创建值上下文，HTTP 流等受管子任务共享有效期。"""
        frame = DatabaseExecution(account_id, datasource, include_deleted, written=written)
        token = self._current.set(frame)
        try:
            yield frame
        finally:
            frame.active = False
            self._current.reset(token)

    @contextmanager
    def options(self, *, datasource=None, include_deleted=None, account_id=None):
        """临时修改当前操作选项，并把写入标记和生成 ID 合并回外层。"""
        parent = self.current()
        with self.scope(
            account_id=account_id
            if account_id is not None
            else (None if parent is None else parent.account_id),
            datasource=datasource
            if datasource is not None
            else (None if parent is None else parent.datasource),
            include_deleted=include_deleted
            if include_deleted is not None
            else (False if parent is None else parent.include_deleted),
        ) as frame:
            if parent is not None:
                frame.written = parent.written
            try:
                yield frame
            finally:
                if parent is not None:
                    parent.written |= frame.written
                    parent.generated_ids.extend(frame.generated_ids)
