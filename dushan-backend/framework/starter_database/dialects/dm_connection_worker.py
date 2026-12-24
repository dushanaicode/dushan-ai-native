import asyncio
import queue
import threading
from collections.abc import Callable
from typing import Any, TypeVar

from loguru import logger

T = TypeVar("T")


def _resolve_future(future: asyncio.Future[Any], has_error: bool, payload: Any) -> None:
    if future.done():
        return
    if has_error:
        future.set_exception(payload)
    else:
        future.set_result(payload)


class DmConnectionWorker:
    """单条达梦物理连接的专用守护线程，串行执行所有 DPI 调用与关闭。"""

    def __init__(self) -> None:
        self._queue: queue.SimpleQueue[
            tuple[
                Callable[[], Any],
                asyncio.AbstractEventLoop | None,
                asyncio.Future[Any] | None,
                bool,
            ]
            | None
        ] = queue.SimpleQueue()
        self._lock = threading.Lock()
        self._tainted = False
        self._closed = False
        self._thread = threading.Thread(
            target=self._run_loop,
            name="dm-async-worker",
            daemon=True,
        )
        self._thread.start()

    def is_tainted(self) -> bool:
        with self._lock:
            return self._tainted

    def _run_loop(self) -> None:
        while True:
            item = self._queue.get()
            if item is None:
                return
            fn, loop, future, skippable = item
            if skippable and future is not None and future.cancelled():
                continue
            try:
                result = fn()
            except BaseException as error:
                if loop is not None and future is not None and not future.cancelled():
                    self._deliver(loop, future, True, error)
                elif isinstance(error, Exception):
                    logger.warning("达梦连接后台清理失败：{}", type(error).__name__)
                else:
                    raise
            else:
                if loop is not None and future is not None and not future.cancelled():
                    self._deliver(loop, future, False, result)

    @staticmethod
    def _deliver(
        loop: asyncio.AbstractEventLoop,
        future: asyncio.Future[Any],
        has_error: bool,
        payload: Any,
    ) -> None:
        if loop.is_closed():
            return
        try:
            loop.call_soon_threadsafe(_resolve_future, future, has_error, payload)
        except RuntimeError:
            if not loop.is_closed():
                raise

    async def run(self, fn: Callable[[], T]) -> T:
        with self._lock:
            if self._tainted or self._closed:
                raise RuntimeError("达梦连接工作线程已失效或关闭")
        loop = asyncio.get_running_loop()
        future: asyncio.Future[T] = loop.create_future()
        self._queue.put((fn, loop, future, True))
        try:
            return await future
        except asyncio.CancelledError:
            with self._lock:
                self._tainted = True
            raise

    def enqueue(self, fn: Callable[[], Any]) -> None:
        with self._lock:
            if self._closed:
                return
        self._queue.put((fn, None, None, False))

    def enqueue_close(self, close_fn: Callable[[], None]) -> None:
        with self._lock:
            if self._closed:
                return
            self._closed = True
            self._tainted = True
        self._queue.put((close_fn, None, None, False))
        self._queue.put(None)

    async def close_and_wait(self, close_fn: Callable[[], None]) -> None:
        with self._lock:
            if self._closed:
                return
            if self._tainted:
                self._closed = True
                tainted = True
            else:
                self._closed = True
                tainted = False
        if tainted:
            self._queue.put((close_fn, None, None, False))
            self._queue.put(None)
            return
        loop = asyncio.get_running_loop()
        future: asyncio.Future[None] = loop.create_future()
        # 关闭物理连接不可因调用方取消或超时被跳过，避免底层 DPI 句柄永久泄漏。
        self._queue.put((close_fn, loop, future, False))
        self._queue.put(None)
        try:
            await future
        except asyncio.CancelledError:
            with self._lock:
                self._tainted = True
            raise
