import asyncio
import hashlib
import hmac
import json
import time

from loguru import logger
from redis.exceptions import RedisError

from framework.starter_cache.config.cache_settings import CacheSettings
from framework.starter_cache.public import CacheHandler
from framework.starter_di.public import Inject, post_construct_hook, service
from framework.starter_mq.config.mq_settings import MQSettings
from framework.starter_security.public import SecuritySettings
from framework.starter_websocket.public import (
    WebSocketErrorCodes,
    WebSocketException,
    WebSocketSettings,
)
from module_im.config.im_settings import ImSettings


@service
class ImGatewayPublisher:
    settings: ImSettings = Inject()
    websocket: WebSocketSettings = Inject()
    security: SecuritySettings = Inject()
    cache: CacheHandler = Inject()
    mq: MQSettings = Inject()
    redis: CacheSettings = Inject()

    @post_construct_hook
    def validate(self) -> None:
        if not self.websocket.enabled:
            raise ValueError("启用 im 要求 config.models.websocket.enabled=true")
        if self.settings.ws_mode == "gateway":
            if self.websocket.cache_client not in {client.name for client in self.redis.clients}:
                raise ValueError("config.models.websocket.cache_client 未在 cache.clients 登记")
            for name, secret in (
                ("websocket.signing_secret", self.websocket.signing_secret),
                ("mq.signing_secret", self.mq.signing_secret),
                ("cache.password", self.redis.password),
            ):
                if secret in (self.settings.signing_secret, self.settings.gateway_token):
                    raise ValueError(f"config.models.im 网关凭据不能复用 {name}")
            # 与本部署的精确订阅 ACL 和网关的应用边界一致，避免发布到无人订阅的频道。
            if self.websocket.namespace != "dushan-ai-native":
                raise ValueError("config.models.websocket.namespace 与网关订阅频道不匹配")
            if self.security.application_id != "dushan-ai-native":
                raise ValueError("config.models.security.application_id 与网关应用不匹配")

    def family_tag(self, family_id: str) -> str:
        value = json.dumps([self.security.application_id, family_id], separators=(",", ":"))
        return hashlib.sha256(value.encode()).hexdigest()

    def encode(self, action: str, **fields) -> bytes:
        body = json.dumps(
            {
                "v": 1,
                "app": self.security.application_id,
                "action": action,
                "issuedAtMs": time.time_ns() // 1_000_000,
                **fields,
            },
            ensure_ascii=False,
            separators=(",", ":"),
            allow_nan=False,
        ).encode()
        if len(body) + 32 > 4096:
            raise WebSocketException(WebSocketErrorCodes.TOO_LARGE)
        key = self.settings.signing_secret.get_secret_value().encode()
        return hmac.digest(key, body, "sha256") + body

    async def publish(self, action: str, **fields) -> int:
        channel = f"{self.websocket.namespace}:im:down:v1"
        client = self.cache.get_client(self.websocket.cache_key())
        try:
            async with asyncio.timeout(self.websocket.command_timeout_seconds):
                subscribers = await client.publish(channel, self.encode(action, **fields))
        except TimeoutError:
            logger.warning("IM_GATEWAY_PUBLISH_FAILED reason=timeout")
            raise
        except RedisError as error:
            logger.warning("IM_GATEWAY_PUBLISH_FAILED reason=redis")
            raise WebSocketException(WebSocketErrorCodes.TRANSPORT) from error
        if subscribers == 0:
            logger.warning("IM_GATEWAY_PUBLISH_FAILED reason=no_subscriber")
        return subscribers
