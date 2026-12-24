import asyncio
import socket
import ssl
from collections.abc import AsyncGenerator
from dataclasses import dataclass

import httpx
from loguru import logger

from framework.common.utils.asyncio_utils import AsyncioUtils
from framework.starter_ai.config.ai_settings import AiSettings
from framework.starter_ai.core.ai_network_guard import AiNetworkGuard
from framework.starter_ai.definitions.constants.ai_error_codes import AiErrorCodes
from framework.starter_ai.exception.ai_exception import AiException
from framework.starter_ai.model.model_target import ModelTarget
from framework.starter_di.decorators.components import framework
from framework.starter_di.definitions.enums.component_scope_enum import ComponentScopeEnum


@dataclass
class _Pool:
    addresses: tuple[str, ...]
    client: httpx.AsyncClient
    users: int = 0


@framework(scope=ComponentScopeEnum.SINGLETON)
class ModelClient:
    """连接池按原始源隔离。URL 只在发包前替换为本次校验的地址。"""

    def __init__(self, settings: AiSettings) -> None:
        self._guard = AiNetworkGuard(settings.private_origins)
        self._clients: dict[str, _Pool] = {}
        self._ssl: ssl.SSLContext | None = None

    async def open(self) -> None:
        if self._ssl is not None:
            raise AiException(AiErrorCodes.ENGINE_UNAVAILABLE)
        self._ssl = await asyncio.to_thread(httpx.create_ssl_context, trust_env=False)

    async def close(self) -> None:
        self._ssl = None
        clients, self._clients = self._clients, {}
        async with asyncio.TaskGroup() as group:
            for pool in clients.values():
                if not pool.users:
                    group.create_task(self._close(pool.client))

    @staticmethod
    async def _close(resource: httpx.Response | httpx.AsyncClient) -> None:
        async with asyncio.timeout(3):
            await resource.aclose()

    async def _resolve(self, base_url: str) -> tuple[httpx.URL, tuple[str, ...]]:
        url = self._guard.base_url(base_url)
        origin = str(url.copy_with(path=""))
        try:
            addresses = await self._guard.addresses(url)
        except socket.gaierror as exc:
            logger.warning("ai.upstream host={} exception={}", url.host, type(exc).__name__)
            raise AiException(AiErrorCodes.UPSTREAM_FAILED) from None
        # 只有校验通过的新地址集能替换旧池。使用中的池由最后一个请求关闭。
        old = self._clients.get(origin)
        if old is not None and old.addresses != addresses:
            del self._clients[origin]
            if not old.users:
                await AsyncioUtils.run_cancellation_shielded(self._close(old.client))
        return url, addresses

    async def validate_base_url(self, base_url: str) -> str:
        try:
            async with asyncio.timeout(10):
                url, _ = await self._resolve(base_url)
        except TimeoutError:
            raise AiException(AiErrorCodes.TIMEOUT) from None
        return str(url)

    def _pool_for(self, origin: str, addresses: tuple[str, ...]) -> _Pool:
        if self._ssl is None:
            raise AiException(AiErrorCodes.ENGINE_UNAVAILABLE)
        if origin not in self._clients:
            transport = httpx.AsyncHTTPTransport(verify=self._ssl, trust_env=False, retries=0)
            # 整轮的单调截止时间由引擎控制，包括连接池等待和慢流。
            client = httpx.AsyncClient(
                transport=transport, trust_env=False, follow_redirects=False, timeout=None
            )
            self._clients[origin] = _Pool(addresses, client)
        pool = self._clients[origin]
        if pool.addresses != addresses:
            # 等待旧池关闭时，另一请求已观察到不同的地址集。
            raise AiException(AiErrorCodes.DESTINATION_DENIED)
        return pool

    @staticmethod
    def _pin(
        request: httpx.Request, target: ModelTarget, url: httpx.URL, address: str
    ) -> httpx.Request:
        if request.url.copy_with(path="") != url.copy_with(path=""):
            raise AiException(AiErrorCodes.DESTINATION_DENIED)
        key = target.credential.get_secret_value()
        if not key or not key.isascii() or not key.isprintable() or key.strip() != key:
            raise AiException(AiErrorCodes.UPSTREAM_FAILED)
        reserved = {
            "host",
            "authorization",
            "content-length",
            "connection",
            "content-encoding",
            "accept-encoding",
            "transfer-encoding",
            "cookie",
            "proxy-authorization",
        }
        headers = {k: v for k, v in request.headers.items() if k not in reserved}
        headers.update(
            {
                "Host": url.netloc.decode("ascii"),
                "Authorization": f"Bearer {key}",
                "Accept-Encoding": "identity",
            }
        )
        return httpx.Request(
            request.method,
            request.url.copy_with(host=address),
            headers=headers,
            content=request.content,
            extensions={"sni_hostname": url.raw_host.decode("ascii")},
        )

    async def stream(
        self, target: ModelTarget, request: httpx.Request
    ) -> AsyncGenerator[bytes, None]:
        url, addresses = await self._resolve(target.base_url)
        outbound = self._pin(request, target, url, addresses[0])
        origin = str(url.copy_with(path=""))
        pool = self._pool_for(origin, addresses)
        pool.users += 1
        try:
            client = pool.client
            # 只发送独立构造的 Request，绝不合并客户端的 Cookie 或鉴权头。
            response = await client.send(outbound, stream=True)
            try:
                client.cookies.clear()
                status = response.status_code
                if status != 200:
                    logger.warning("ai.upstream host={} status={}", url.host, status)
                    if status in (401, 403):
                        raise AiException(AiErrorCodes.UPSTREAM_DENIED)
                    if status in (402, 429):
                        raise AiException(AiErrorCodes.UPSTREAM_LIMITED)
                    if 300 <= status < 500:
                        raise AiException(AiErrorCodes.UPSTREAM_REJECTED)
                    raise AiException(AiErrorCodes.UPSTREAM_FAILED)
                media = response.headers.get("content-type", "").partition(";")[0].strip().lower()
                if (
                    media != "text/event-stream"
                    or response.headers.get("content-encoding", "identity").lower() != "identity"
                ):
                    raise AiException(AiErrorCodes.INVALID_STREAM)
                size = 0
                async for chunk in response.aiter_raw():
                    size += len(chunk)
                    if size > 1024 * 1024:
                        raise AiException(AiErrorCodes.INVALID_STREAM)
                    yield chunk
            finally:
                await AsyncioUtils.run_cancellation_shielded(self._close(response))
        except (httpx.HTTPError, httpx.InvalidURL) as exc:
            logger.warning("ai.upstream host={} exception={}", url.host, type(exc).__name__)
            raise AiException(AiErrorCodes.UPSTREAM_FAILED) from None
        finally:
            pool.users -= 1
            if not pool.users and self._clients.get(origin) is not pool:
                await AsyncioUtils.run_cancellation_shielded(self._close(pool.client))
