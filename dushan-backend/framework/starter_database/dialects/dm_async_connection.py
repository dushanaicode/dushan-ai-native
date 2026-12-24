import dmPython
from dmSQLAlchemy.dmasync import AsyncAdapt_dmasync_connection

from framework.starter_database.dialects.dm_async_cursor import DmAsyncCursor
from framework.starter_database.dialects.dm_connection_worker import DmConnectionWorker


class DmAsyncConnection(AsyncAdapt_dmasync_connection):
    """达梦异步连接适配：所有 DPI 操作串行在独占线程，超时后立即剥离不再归还连接池。"""

    __slots__ = ("_connection", "_worker")

    def __init__(self, dbapi, connection, worker: DmConnectionWorker):
        super().__init__(dbapi, connection)
        self._worker = worker

    @staticmethod
    def close_raw(connection) -> None:
        raw = connection._conn
        if raw is None:
            return
        connection._conn = None
        connection.closed = True
        raw.close()

    @property
    def is_tainted(self) -> bool:
        return self._worker.is_tainted()

    def _require_usable(self) -> None:
        if self._worker.is_tainted():
            raise dmPython.InterfaceError("达梦连接因超时或取消已失效")

    def cursor(self):
        self._require_usable()
        return DmAsyncCursor(self)

    def commit(self) -> None:
        self._require_usable()
        try:
            self.await_(self._worker.run(self._connection._conn.commit))
        except Exception as error:
            self._handle_exception(error)

    def rollback(self) -> None:
        self._require_usable()
        try:
            self.await_(self._worker.run(self._connection._conn.rollback))
        except Exception as error:
            self._handle_exception(error)

    def close(self) -> None:
        self.await_(self._worker.close_and_wait(lambda: self.close_raw(self._connection)))

    def terminate(self) -> None:
        self._worker.enqueue_close(lambda: self.close_raw(self._connection))
