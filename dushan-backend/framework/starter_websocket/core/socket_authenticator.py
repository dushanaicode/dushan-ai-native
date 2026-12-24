import asyncio
import re
import time
from urllib.parse import parse_qsl

from starlette.datastructures import Headers

from framework.starter_ip.core.client_ip_resolver import ClientIpResolver
from framework.starter_websocket.definitions.constants.websocket_constants import WebSocketConstants
from framework.starter_websocket.definitions.constants.websocket_error_codes import (
    WebSocketErrorCodes,
)
from framework.starter_websocket.exception.websocket_exception import WebSocketException
from framework.starter_websocket.model.socket_handshake import SocketHandshake


class SocketAuthenticator:
    """只消费一次性票据；清除 scope 中的凭证后才 accept/拒绝，避免协议日志泄漏。"""

    def __init__(self, runtime, tickets, trusted_proxies):
        self.runtime, self.tickets, self.trusted_proxies = runtime, tickets, trusted_proxies
        self.pending = 0

    async def authenticate(self, websocket):
        runtime = self.runtime
        raw_query = websocket.scope["query_string"]
        websocket.scope["query_string"] = b""
        original_headers = websocket.scope["headers"]
        safe_headers = []
        forbidden = False
        for key, value in original_headers:
            name = key.decode("latin-1").lower()
            if WebSocketConstants.credential_header(name):
                forbidden = True
            elif name not in {"cookie", "sec-websocket-protocol"}:
                safe_headers.append((key, value))
        websocket.scope["headers"] = safe_headers
        if forbidden:
            raise WebSocketException(WebSocketErrorCodes.POLICY)
        if not runtime.accepting:
            raise WebSocketException(WebSocketErrorCodes.CLOSED)
        if self.pending >= runtime.settings.max_pending_handshakes:
            raise WebSocketException(WebSocketErrorCodes.CAPACITY)
        self.pending += 1
        try:
            async with asyncio.timeout(runtime.settings.handshake_timeout_seconds):
                headers = Headers(raw=original_headers)
                if b"%" in raw_query or b"+" in raw_query:
                    raise WebSocketException(WebSocketErrorCodes.POLICY)
                try:
                    pairs = parse_qsl(
                        raw_query.decode("ascii"),
                        keep_blank_values=True,
                        strict_parsing=True,
                        max_num_fields=4,
                    )
                except (ValueError, UnicodeError) as error:
                    raise WebSocketException(WebSocketErrorCodes.PROTOCOL, cause=error) from error
                params = dict(pairs)
                if len(pairs) != len(params) or set(params) != {"ticket", "audience"}:
                    raise WebSocketException(WebSocketErrorCodes.POLICY)
                if re.fullmatch(r"[A-Za-z0-9_-]{16,512}", params["ticket"]) is None:
                    raise WebSocketException(WebSocketErrorCodes.AUTHENTICATION)
                origin = headers.getlist("origin")
                audience = runtime.registry.audience(params["audience"])
                allowed = (
                    runtime.settings.allowed_origins
                    if audience.origins is None
                    else audience.origins
                )
                if len(origin) != 1 or origin[0] not in allowed:
                    raise WebSocketException(WebSocketErrorCodes.POLICY)
                requested = websocket.scope["subprotocols"]
                if len(requested) > 1 or any(
                    value not in runtime.settings.subprotocols for value in requested
                ):
                    raise WebSocketException(WebSocketErrorCodes.POLICY)
                protocol = next(
                    (value for value in runtime.settings.subprotocols if value in requested), None
                )
                if audience.external:
                    raise WebSocketException(WebSocketErrorCodes.POLICY)
                peer = websocket.scope["client"]
                client_ip = ClientIpResolver.resolve_client_ip(
                    headers, None if peer is None else peer[0], self.trusted_proxies
                )
                started = time.monotonic()

                async def resolve(*, application_id, domain):
                    return await self.tickets.consume(
                        params["ticket"],
                        application_id=application_id,
                        domain=domain,
                        audience=audience.key,
                    )

                async def authorized(session):
                    allowed = await runtime.security.allowed_policies(
                        runtime.registry.policies(audience.key)
                    )
                    return SocketHandshake(
                        session,
                        audience.key,
                        allowed,
                        started,
                        client_ip,
                        headers.get("accept-language"),
                        protocol,
                    )

                return await runtime.security.run_authenticated(
                    resolve, audience.policy, authorized
                )
        finally:
            self.pending -= 1

    async def refresh(self, connection):
        runtime = self.runtime
        started = time.monotonic()

        async def current(session):
            allowed = await runtime.security.allowed_policies(
                runtime.registry.policies(connection.audience)
            )
            return session, allowed

        async with asyncio.timeout(runtime.settings.authorization_timeout_seconds):
            session, allowed = await runtime.security.run_session_reference(
                connection.session, runtime.registry.audience(connection.audience).policy, current
            )
        connection.session = session
        connection.allowed_events = allowed
        connection.validated_at = started
