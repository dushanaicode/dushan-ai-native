import asyncio
import math

import dmAsync
from dmSQLAlchemy.dmasync import DMAdaptDBAPI
from sqlalchemy.util import await_only

from framework.common.exception.exceptions.configuration_exception import ConfigurationException
from framework.starter_database.dialects.dm_async_connection import DmAsyncConnection
from framework.starter_database.dialects.dm_connection_worker import DmConnectionWorker


class DmAsyncDbapi(DMAdaptDBAPI):
    """原厂 DPI 连接在独占工作线程中创建，超时/取消立即返回并排队关闭底层句柄。"""

    @staticmethod
    def _require_positive_timeout(value, field_name: str) -> int:
        if (
            value is None
            or isinstance(value, bool)
            or not isinstance(value, (int, float))
            or not math.isfinite(value)
            or value <= 0
        ):
            raise ConfigurationException(msg=f"达梦数据库连接参数 {field_name} 必须为有限正数")
        return max(1, math.ceil(value))

    def connect(self, *args, **kwargs):
        connection, worker = await_only(self._connect(*args, **kwargs))
        return DmAsyncConnection(self, connection, worker)

    @classmethod
    async def _connect(cls, *args, **kwargs):
        # 原厂方言同时传入 dsn 与 host；dmAsync 明确要求二选一，以完整 dsn 为准。
        if "dsn" in kwargs and kwargs["dsn"] is not None:
            kwargs.pop("host", None)
            kwargs.pop("port", None)
        if "database" in kwargs:
            kwargs["schema"] = kwargs.pop("database")
        connection_timeout = cls._require_positive_timeout(
            kwargs["connection_timeout"] if "connection_timeout" in kwargs else None,
            "connection_timeout",
        )
        kwargs["connection_timeout"] = connection_timeout
        if "login_timeout" in kwargs and kwargs["login_timeout"] is not None:
            kwargs["login_timeout"] = cls._require_positive_timeout(
                kwargs["login_timeout"], "login_timeout"
            )
        else:
            kwargs["login_timeout"] = connection_timeout
        loop = asyncio.get_running_loop()
        worker = DmConnectionWorker()
        created = []

        def open_connection():
            connection = dmAsync.connect(*args, loop=loop, **kwargs)
            created.append(connection)
            return connection

        def close_created():
            if created:
                DmAsyncConnection.close_raw(created[0])

        try:
            connection = await worker.run(open_connection)
        except BaseException:
            worker.enqueue_close(close_created)
            raise
        return connection, worker
