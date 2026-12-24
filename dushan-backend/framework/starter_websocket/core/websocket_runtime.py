import asyncio
import hashlib
import random
import time
from collections import Counter, deque
from contextvars import Context
from uuid import uuid4

from loguru import logger
from redis.asyncio.cluster import RedisCluster
from starlette.websockets import WebSocketDisconnect

from framework.common.utils.asyncio_utils import AsyncioUtils
from framework.starter_di.context.application_state_enum import ApplicationStateEnum
from framework.starter_monitor.spi.monitor_provider import MonitorProvider
from framework.starter_security.spi.security_execution_provider import SecurityExecutionProvider
from framework.starter_websocket.core.online_registry import OnlineRegistry
from framework.starter_websocket.core.redis_socket_transport import RedisSocketTransport
from framework.starter_websocket.core.socket_authenticator import SocketAuthenticator
from framework.starter_websocket.core.socket_codec import SocketCodec
from framework.starter_websocket.core.socket_connection import (
    SocketConnection,
    SocketDrainTimeoutError,
)
from framework.starter_websocket.definitions.constants.websocket_error_codes import (
    WebSocketErrorCodes,
)
from framework.starter_websocket.definitions.enums.socket_transport import SocketTransport
from framework.starter_websocket.exception.websocket_exception import WebSocketException
from framework.starter_websocket.model.socket_message import SocketMessage


class WebSocketRuntime:
    """应用拥有连接、心跳和 transport；所有长连接在 DI drain 前退出。"""

    def __init__(
        self,
        settings,
        application,
        registry,
        security: SecurityExecutionProvider,
        cache,
        tickets,
        monitor: MonitorProvider,
        translator,
        trusted_proxies,
        logging_owner,
        listener,
    ):
        self.settings, self.application, self.registry, self.security = (
            settings,
            application,
            registry,
            security,
        )
        self.monitor, self.translator, self.logging_owner, self.listeners = (
            monitor,
            translator,
            logging_owner,
            listener,
        )
        self.instance = uuid4().hex
        self.codec = SocketCodec(settings)
        self.authenticator = SocketAuthenticator(self, tickets, trusted_proxies)
        self.connections = {}
        self._heartbeat_changed = asyncio.Event()
        self.member_counts = Counter()
        self.errors = deque(maxlen=64)
        self.handled = self.slow_connections = self.rejected_envelopes = self.listener_failures = 0
        self.shutdown_drain_timeouts = self.send_drain_timeouts = self.undelivered_messages = 0
        self.peak_inbound = self.peak_outbound = 0
        self.phase = "new"
        self.transport = self.online = None
        self._heartbeat = self._lease = self._quiesce_task = self._close_task = None
        self.handshakes = set()
        if settings.transport is SocketTransport.REDIS:
            if cache is None:
                raise WebSocketException(WebSocketErrorCodes.CONFIGURATION)
            client = cache.get_client(settings.cache_key())
            if isinstance(client, RedisCluster):
                raise WebSocketException(WebSocketErrorCodes.CONFIGURATION)
            application_key = hashlib.sha256(security.application_id.encode()).hexdigest()[:16]
            prefix = cache.build_full_key(
                settings.cache_key(), settings.namespace + ":" + application_key
            )
            self.online = OnlineRegistry(self, client, prefix)
            self.transport = RedisSocketTransport(self, client, prefix + ":broadcast")

    @property
    def accepting(self):
        return self.phase == "ready" and (self.online is None or self.online.valid)

    @property
    def is_ready(self) -> bool:
        """心跳、在线租约与跨进程广播均可用时，启用的 WebSocket 才就绪。"""
        if (
            not self.accepting
            or self.application.state is not ApplicationStateEnum.READY
            or self._heartbeat is None
            or self._heartbeat.done()
            or self._quiesce_task is not None
            or self._close_task is not None
        ):
            return False
        return self.transport is None or (
            self.transport.is_ready and self._lease is not None and not self._lease.done()
        )

    async def call(self, awaitable):
        async with asyncio.timeout(self.settings.command_timeout_seconds):
            return await awaitable

    async def open(self):
        self.phase = "starting"
        logger.info(
            "【WebSocketStarter】开始初始化 WebSocket 运行时：{}", self.settings.transport.value
        )
        if self.online is not None:
            await self.call(self.online.open())
            await self.transport.open()
            self._lease = asyncio.create_task(
                self._renew(), context=Context(), name="websocket-instance"
            )
            logger.info("【WebSocketStarter】Redis 在线注册、广播传输与实例续租已启动")
        else:
            logger.info("【WebSocketStarter】已选择进程内消息传输")
        self._heartbeat = asyncio.create_task(
            self._heartbeats(), context=Context(), name="websocket-heartbeats"
        )
        self.phase = "ready"
        logger.info("【WebSocketStarter】运行时初始化完成，连接心跳任务已登记")

    async def authorize(self, websocket, endpoint):
        task = asyncio.current_task()
        self.handshakes.add(task)
        try:
            handshake = await self.authenticator.authenticate(websocket)
        except asyncio.CancelledError:
            raise
        except Exception as error:
            self.record_error(error)
            # accept 前 close 按 ASGI 转换为拒绝握手，不伪造已建立连接的错误帧。
            code = 1013 if isinstance(error, TimeoutError) else 4001
            if isinstance(error, WebSocketException):
                code = {
                    WebSocketErrorCodes.POLICY: 4002,
                    WebSocketErrorCodes.PROTOCOL: 4002,
                    WebSocketErrorCodes.CAPACITY: 1013,
                    WebSocketErrorCodes.CLOSED: 1001,
                }.get(error.error_code, 4001)
            await self._reject(websocket, code)
            return
        finally:
            self.handshakes.discard(task)
        if not self.accepting:
            await self._reject(websocket, 1001)
            return
        await endpoint(websocket, handshake)

    async def _reject(self, websocket, code):
        try:
            await self.call(websocket.close(code))
        except (OSError, WebSocketDisconnect, RuntimeError, TimeoutError) as error:
            self.record_error(error)

    @staticmethod
    def _member_key(connection):
        session = connection.session
        return (
            session.realm.value,
            session.application_id,
            session.domain,
            session.account_id,
        )

    async def serve(self, websocket, handshake):
        await websocket.accept(subprotocol=handshake.subprotocol)
        connection = SocketConnection(self, websocket, handshake)
        member = self._member_key(connection)
        if (
            not self.accepting
            or len(self.connections) >= self.settings.max_connections
            or self.member_counts[member] >= self.settings.max_connections_per_member
        ):
            await self._reject(websocket, 4003)
            return
        self.connections[connection.id] = connection
        self.member_counts[member] += 1
        connection.created_at = time.time()
        interval = self.settings.authorization_refresh_seconds
        connection.next_refresh = connection.validated_at + random.uniform(interval / 2, interval)
        try:
            if self.online is not None:
                await self.call(self.online.add(connection.information))
            await self.notify("connected", connection.information)
            if connection._close_task is None:
                self._heartbeat_changed.set()
                await connection.run()
        except asyncio.CancelledError:
            await AsyncioUtils.run_cancellation_shielded(
                connection.close(), propagate_cancellation=False
            )
            raise
        except Exception as error:
            self.record_error(error)
            await connection.close(1011)
        finally:
            await AsyncioUtils.run_cancellation_shielded(
                connection.close(), propagate_cancellation=False
            )

    async def remove(self, connection):
        if self.connections.get(connection.id) is not connection:
            return
        del self.connections[connection.id]
        member = self._member_key(connection)
        self.member_counts[member] -= 1
        if not self.member_counts[member]:
            del self.member_counts[member]
        self.peak_inbound = max(self.peak_inbound, connection.peak_inbound)
        self.peak_outbound = max(self.peak_outbound, connection.peak_outbound)
        try:
            if self.online is not None:
                await self.call(self.online.remove(connection.information))
        except Exception as error:
            # 失败移除由续租补清理，不阻断本地收尾和断连通知。
            self.record_error(error)
        finally:
            await self.notify("disconnected", connection.information, connection.close_code)

    async def notify(self, method, *args):
        for listener in self.listeners:
            try:
                if listener.audience != args[0].audience:
                    continue
                await self.call(
                    self.application.tasks.run_isolated(lambda: getattr(listener, method)(*args))
                )
            except Exception as error:
                self.listener_failures += 1
                self.record_error(error)

    @staticmethod
    def matches(information, target):
        return OnlineRegistry.matches(information, target)

    def receive_delivery(self, envelope):
        if not self.accepting:
            return 0
        selected = tuple(self.connections.values())
        if envelope.action == "invalidate":
            total = 0
            for connection in selected:
                if (
                    connection.created_at <= envelope.issued_at
                    and envelope.family_id == connection.session.family_id
                ):
                    connection.request_close(4001)
                    total += 1
            return total
        target, message = envelope.target, envelope.message
        try:
            self.registry.event_payload(target.audience, message.type, message.payload)
        except WebSocketException:
            self.rejected_envelopes += 1
            return 0
        return sum(
            connection.enqueue(message)
            for connection in selected
            if self.matches(connection.information, target)
        )

    async def _heartbeats(self):
        await self.application.wait_until_ready()
        interval = self.settings.authorization_refresh_seconds
        limit = self.settings.authorization_concurrency
        changed = self._heartbeat_changed
        running = set()

        async def refresh(key, connection):
            try:
                if connection.phase == "active":
                    await self.authenticator.refresh(connection)
                    connection.next_refresh = connection.validated_at + interval
            except asyncio.CancelledError:
                raise
            except Exception as error:
                connection.request_close(4001, error)
            finally:
                running.remove(key)
                changed.set()

        async with asyncio.TaskGroup() as tasks:
            while self.phase == "ready":
                changed.clear()
                now = time.monotonic()
                deadline = None
                due = []
                for key, connection in self.connections.items():
                    if connection.phase != "active":
                        continue
                    heartbeat = connection.heartbeat_at
                    if heartbeat is not None:
                        if heartbeat <= now:
                            if connection.awaiting_pong:
                                # 在途复核结束会唤醒循环。让撤销先关闭，避免进入空闲排空。
                                if key not in running:
                                    connection.request_close(1001)
                                continue
                            # 排队不代表已发送。发送成功后才开始等待 pong。
                            connection.heartbeat_at = None
                            connection.enqueue(SocketMessage(type="ping"), builtin=True)
                        elif deadline is None or heartbeat < deadline:
                            deadline = heartbeat
                    if key in running or len(running) == limit:
                        continue
                    if connection.next_refresh <= now:
                        due.append((connection.next_refresh, key, connection))
                    elif deadline is None or connection.next_refresh < deadline:
                        deadline = connection.next_refresh

                for _, key, connection in sorted(due)[: limit - len(running)]:
                    running.add(key)
                    tasks.create_task(refresh(key, connection), context=Context())

                # 名额用完时只等心跳、新连接或单次复核完成，不等其余在途任务。
                if deadline is None:
                    await changed.wait()
                else:
                    timer = asyncio.get_running_loop().call_later(
                        deadline - time.monotonic(), changed.set
                    )
                    try:
                        await changed.wait()
                    finally:
                        timer.cancel()

    async def _renew(self):
        while self.phase in {"starting", "ready"}:
            await asyncio.sleep(self.settings.instance_renew_seconds)
            try:
                await self.call(self.online.renew())
            except asyncio.CancelledError:
                raise
            except Exception as error:
                self.record_error(error)
                if not self.online.valid:
                    for connection in tuple(self.connections.values()):
                        connection.request_close(1013)
                    return

    def record_error(self, error):
        self.errors.append(error)
        if isinstance(error, SocketDrainTimeoutError):
            if error.phase == "shutdown":
                self.shutdown_drain_timeouts += 1
            elif error.phase == "send":
                self.send_drain_timeouts += 1
            self.undelivered_messages += error.undelivered_inbound + error.undelivered_outbound
            logger.warning(
                "WebSocket 排空超时 phase={} undelivered_inbound={} undelivered_outbound={}",
                error.phase,
                error.undelivered_inbound,
                error.undelivered_outbound,
            )
            return
        logger.warning("WebSocket 操作异常 error_type={}", type(error).__name__)

    async def quiesce(self):
        if self._quiesce_task is None:
            self.phase = "draining"
            self._quiesce_task = asyncio.create_task(
                self._quiesce(), context=Context(), name="websocket-quiesce"
            )
        await asyncio.shield(self._quiesce_task)

    async def _quiesce(self):
        errors = []
        if self._heartbeat is not None:
            self._heartbeat.cancel()
            await asyncio.gather(self._heartbeat, return_exceptions=True)
        if self.transport is not None:
            try:
                await self.transport.close()
            except Exception as error:
                errors.append(error)
        for task in tuple(self.handshakes):
            task.cancel()
        await asyncio.gather(*tuple(self.handshakes), return_exceptions=True)
        results = await asyncio.gather(
            *(connection.close() for connection in tuple(self.connections.values())),
            return_exceptions=True,
        )
        errors.extend(error for error in results if isinstance(error, Exception))
        if errors:
            raise ExceptionGroup("WebSocket 连接排空失败", errors)

    async def close(self):
        if self._close_task is None:
            self._close_task = asyncio.create_task(
                self._close(), context=Context(), name="websocket-close"
            )
        await asyncio.shield(self._close_task)

    async def _close(self):
        errors = []
        try:
            await self.quiesce()
        except Exception as error:
            errors.append(error)
        if self._lease is not None:
            self._lease.cancel()
            await asyncio.gather(self._lease, return_exceptions=True)
        if self.online is not None:
            try:
                await self.call(self.online.close())
            except Exception as error:
                errors.append(error)
        self.phase = "closed"
        if errors:
            raise ExceptionGroup("WebSocket 关闭失败", errors)

    def resources(self):
        return {
            "state": self.phase,
            "instance_id": self.instance,
            "connections": len(self.connections),
            "handshakes": self.authenticator.pending,
            "inbound": sum(connection.inbound.qsize() for connection in self.connections.values()),
            "outbound": sum(
                connection.outbound.qsize() for connection in self.connections.values()
            ),
            "peak_inbound": max(
                [
                    self.peak_inbound,
                    *(connection.peak_inbound for connection in self.connections.values()),
                ]
            ),
            "peak_outbound": max(
                [
                    self.peak_outbound,
                    *(connection.peak_outbound for connection in self.connections.values()),
                ]
            ),
            "active_handlers": sum(
                connection.active_handlers for connection in self.connections.values()
            ),
            "handled": self.handled,
            "slow_connections": self.slow_connections,
            "rejected_envelopes": self.rejected_envelopes,
            "listener_failures": self.listener_failures,
            "shutdown_drain_timeouts": self.shutdown_drain_timeouts,
            "send_drain_timeouts": self.send_drain_timeouts,
            "undelivered_messages": self.undelivered_messages,
            "error_types": tuple(type(error).__name__ for error in self.errors),
            "subscription_connected": self.transport is not None and self.transport.connected,
            "subscription_reconnects": 0 if self.transport is None else self.transport.reconnects,
            "instance_lease_valid": self.online is not None and self.online.valid,
        }
