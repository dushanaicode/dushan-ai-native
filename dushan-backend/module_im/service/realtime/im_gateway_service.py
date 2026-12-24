import hashlib
import time
from uuid import uuid4

from framework.common.exception import ServiceException
from framework.common.utils import JsonUtils
from framework.starter_cache.public import CacheHandler
from framework.starter_di.public import Inject, conditional, service
from framework.starter_security.public import (
    LoginSession,
    OpaqueToken,
    SecurityErrorCodes,
    SecurityException,
    SecurityService,
    TokenProvider,
)
from framework.starter_websocket.public import (
    SocketMessage,
    WebSocketErrorCodes,
    WebSocketException,
    WebSocketService,
    WebSocketTicketProvider,
)
from module_im.config.im_settings import ImSettings
from module_im.controller.internal.consume_request import ConsumeRequest
from module_im.controller.internal.delivery_request import DeliveryRequest
from module_im.controller.internal.ready_request import ReadyRequest
from module_im.controller.internal.session_request import SessionRequest
from module_im.dal.cache.im_cache_keys import ImCacheKeys
from module_im.framework.websocket.im_gateway_publisher import ImGatewayPublisher
from module_im.framework.websocket.im_realtime_payload import ImRealtimePayload
from module_im.framework.websocket.im_realtime_projection import ImRealtimeProjection
from module_im.framework.websocket.im_service_socket import (
    MEMBER_POLICY,
    SERVICE_POLICY,
    RefreshPayload,
    ServiceProjection,
)
from module_im.framework.websocket.im_socket_audience import IM_POLICY

POLICIES = {"im": IM_POLICY, "im-service": SERVICE_POLICY, "im-member": MEMBER_POLICY}


@conditional(lambda config: config.get_config(ImSettings).ws_mode == "gateway")
@service
class ImGatewayService:
    security: SecurityService = Inject()
    tickets: WebSocketTicketProvider = Inject()
    tokens: TokenProvider = Inject()
    cache: CacheHandler = Inject()
    websocket: WebSocketService = Inject()
    publisher: ImGatewayPublisher = Inject()
    projection: ImRealtimeProjection = Inject()
    service_projection: ServiceProjection = Inject()

    @staticmethod
    def _version(session: LoginSession) -> str:
        # 与直连冻结相同的版本。只保存摘要，不序列化 LoginSession。
        *identity, scopes = SecurityService.session_version(session)
        return hashlib.sha256(JsonUtils.to_json_bytes([*identity, sorted(scopes)])).hexdigest()

    @staticmethod
    def _deadline(expires_at_ms: int) -> int:
        return min(expires_at_ms, time.time_ns() // 1_000_000 + 90_000)

    def _reference_key(self, ref: str) -> str:
        return self.cache.build_full_key(ImCacheKeys.REFERENCE, OpaqueToken.digest(ref))

    async def consume(self, body: ConsumeRequest) -> dict:
        runtime = self.websocket.require_runtime()
        audience = runtime.registry.audience(body.audience)
        origins = runtime.settings.allowed_origins if audience.origins is None else audience.origins
        if not audience.external or body.origin not in origins:
            raise WebSocketException(WebSocketErrorCodes.POLICY)

        async def resolve(*, application_id, domain):
            return await self.tickets.consume(
                body.ticket, application_id=application_id, domain=domain, audience=body.audience
            )

        async def bind(session: LoginSession):
            ref = OpaqueToken.generate()
            expires = int(session.expires_at.timestamp() * 1000)
            binding = {
                "v": 1,
                "clientId": uuid4().hex,
                "app": session.application_id,
                "domain": session.domain,
                "accountId": session.account_id,
                "audience": body.audience,
                "familyTag": self.publisher.family_tag(session.family_id),
                "expiresAtMs": expires,
            }
            stored = await self.cache.get_client(ImCacheKeys.REFERENCE).set(
                self._reference_key(ref),
                JsonUtils.to_json_bytes(
                    {**binding, "digest": session.token_digest, "version": self._version(session)}
                ),
                nx=True,
                pxat=self._deadline(expires),
            )
            if not stored:
                raise SecurityException(SecurityErrorCodes.UNAVAILABLE)
            return {**binding, "ref": ref}

        return await self.security.run_authenticated(resolve, audience.policy, bind)

    async def check(self, body: ReadyRequest | SessionRequest | DeliveryRequest) -> dict:
        runtime = self.websocket.require_runtime()
        client = self.cache.get_client(ImCacheKeys.REFERENCE)
        if isinstance(body, ReadyRequest):
            if not runtime.is_ready:
                raise WebSocketException(WebSocketErrorCodes.CLOSED)
            for key, policy in POLICIES.items():
                audience = runtime.registry.audience(key)
                if not audience.external or audience.policy != policy:
                    raise WebSocketException(WebSocketErrorCodes.CONFIGURATION)
                if key == "im":
                    runtime.registry.event(key, "im-message")
                else:
                    runtime.registry.event(key, "im-service-message")
                    runtime.registry.event(key, "im-service-refresh")
            await client.ping()
            return {"v": 1, "mode": "gateway", "audiences": list(POLICIES)}

        audience = runtime.registry.audience(body.audience)
        if not audience.external or audience.policy != POLICIES[body.audience]:
            raise WebSocketException(WebSocketErrorCodes.CONFIGURATION)
        key = self._reference_key(body.ref)
        raw = await client.get(key)
        if raw is None:
            return {"decision": "close"}
        binding = JsonUtils.loads(raw)
        if (
            binding["clientId"] != body.client_id
            or binding["audience"] != body.audience
            or binding["app"] != self.security.settings.application_id
            or binding["domain"] != audience.policy.domain
            or binding["expiresAtMs"] <= time.time_ns() // 1_000_000
        ):
            return {"decision": "close"}

        async def resolve(*, application_id, domain):
            session = await self.tokens.resolve(
                binding["digest"], application_id=application_id, domain=domain
            )
            if session is None:
                raise SecurityException(SecurityErrorCodes.INVALID)
            return session

        async def verify(session: LoginSession):
            if (
                binding["expiresAtMs"] <= time.time_ns() // 1_000_000
                or session.token_digest != binding["digest"]
                or session.account_id != binding["accountId"]
                or self._version(session) != binding["version"]
                or int(session.expires_at.timestamp() * 1000) != binding["expiresAtMs"]
            ):
                return {"decision": "close"}
            if body.op == "session":
                # PEXPIREAT 不会复活并发过期的引用，且不延长原始登录。
                if not await client.pexpireat(key, self._deadline(binding["expiresAtMs"])):
                    return {"decision": "close"}
                return {"decision": "keep"}
            if body.audience == "im":
                if body.op == "refresh":
                    return {"decision": "drop"}
                sender = await self.projection.sender_for_recipient(body.conversation_id, body.seq)
                if sender is None:
                    return {"decision": "drop"}
                payload = ImRealtimePayload(conversation_id=body.conversation_id, seq=body.seq)
                frame = SocketMessage(
                    type="im-message", sender_id=sender, payload=payload.to_response()
                )
            else:
                if body.op == "refresh":
                    event = "im-service-refresh"
                    payload = RefreshPayload()
                else:
                    event = "im-service-message"
                    payload = ImRealtimePayload(conversation_id=body.conversation_id, seq=body.seq)
                try:
                    projected = await self.service_projection.for_recipient(payload)
                except ServiceException as error:
                    if error.is_system_error:
                        raise
                    return {"decision": "drop"}
                if projected is None:
                    return {"decision": "drop"}
                frame = SocketMessage(type=event, payload=payload.to_response())
            return {
                "decision": "deliver",
                "frame": frame.model_dump(mode="json", by_alias=True, exclude_none=True),
            }

        try:
            return await self.security.run_authenticated(resolve, audience.policy, verify)
        except SecurityException as error:
            if error.is_system_error:
                raise
            return {"decision": "close"}
