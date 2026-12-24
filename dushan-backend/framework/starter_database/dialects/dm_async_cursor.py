import dmAsync
from dmSQLAlchemy.dmasync import AsyncAdapt_dmasync_cursor
from sqlalchemy.util.concurrency import in_greenlet


class DmAsyncCursor(AsyncAdapt_dmasync_cursor):
    """达梦游标在连接独占线程中执行查询并缓冲结果，允许上层超时立即取消。"""

    __slots__ = ("_cursor", "_worker")

    def _make_new_cursor(self, connection):
        self._worker = self._adapt_connection._worker
        impl = self.await_(self._worker.run(connection._conn.cursor))
        return dmAsync.Cursor(connection, impl, connection._timeout, False)

    def _aenter_cursor(self, cursor):
        return cursor

    def execute(self, operation, parameters=None):
        return self._execute_buffered(operation, parameters)

    async def _execute_buffered(self, operation, parameters):
        def run():
            raw = self._cursor.raw
            if parameters is None:
                raw.execute(operation)
            else:
                raw.execute(operation, parameters)
            if self._cursor.description and not self.server_side:
                return raw.fetchall()
            return None

        rows = await self._worker.run(run)
        if rows is not None:
            self._rows.extend(rows)

    def fetchall(self):
        rows = list(self._rows)
        self._rows.clear()
        return rows

    def fetchone(self):
        return self._rows.popleft() if self._rows else None

    def executemany(self, operation, parameters):
        return self._worker.run(lambda: self._cursor.raw.executemany(operation, parameters))

    def close(self):
        self._rows.clear()
        if self._cursor is None or self._cursor.closed:
            return
        if self._worker.is_tainted():
            self._cursor.closed = True
            return
        raw = self._cursor.raw
        self._cursor.closed = True
        if in_greenlet():
            self.await_(self._worker.run(raw.close))
        else:
            self._worker.enqueue(raw.close)
