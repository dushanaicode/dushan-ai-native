from __future__ import annotations

import hashlib
import hmac
from datetime import datetime, timezone
from typing import override
from uuid import uuid4

from joserfc import jwt
from joserfc.errors import JoseError
from joserfc.jwk import OctKey

from framework.starter_di.public import (
    Inject,
    service,
)
from framework.starter_security.public import (
    LoginSession,
    MessageSecurityProvider,
    SecurityErrorCodes,
    SecurityException,
    WorkloadIdentity,
    WorkloadMessage,
)
from module_system.config.system_settings import SystemSettings
from module_system.service.oauth2.oauth2_token_service import OAuth2TokenService
from module_system.service.workload.system_workload_service import SystemWorkloadService


@service(interface=MessageSecurityProvider)
class SystemMessageSecurityProvider(MessageSecurityProvider):
    """MQ 消息证明：HS256 绑定正文摘要、受众和有效期，验证时重读会话或重新认证服务来源。"""

    settings: SystemSettings = Inject()
    tokens: OAuth2TokenService = Inject()
    workloads: SystemWorkloadService = Inject()

    def _key(self):
        secret = self.settings.message_signing_key
        if secret is None or len(secret.get_secret_value()) < 32:
            raise SecurityException(SecurityErrorCodes.CONFIGURATION)
        return secret.get_secret_value()

    @staticmethod
    def _require_str_claim(claims: dict, key: str) -> str:
        if key not in claims:
            raise SecurityException(SecurityErrorCodes.INVALID)
        value = claims[key]
        if not isinstance(value, str) or not value:
            raise SecurityException(SecurityErrorCodes.INVALID)
        return value

    def _issue(self, identity, payload, audience, **claims):
        if (
            not isinstance(identity.domain, str)
            or not identity.domain
            or identity.domain != identity.domain.strip()
        ):
            raise SecurityException(SecurityErrorCodes.INVALID)
        now = int(datetime.now(timezone.utc).timestamp())
        exp = min(
            now + self.settings.message_lifetime_seconds, int(identity.expires_at.timestamp())
        )
        if exp <= now:
            raise SecurityException(SecurityErrorCodes.EXPIRED)
        values = {
            "iss": identity.application_id,
            "domain": identity.domain,
            "aud": audience,
            "iat": now,
            "exp": exp,
            "jti": uuid4().hex,
            "payload": hashlib.sha256(payload).hexdigest(),
            **claims,
        }
        return jwt.encode({"alg": "HS256"}, values, OctKey.import_key(self._key().encode())).encode(
            "ascii"
        )

    def _verify(self, proof, payload, application_id, domain, audience):
        if not isinstance(domain, str) or not domain or domain != domain.strip():
            raise SecurityException(SecurityErrorCodes.INVALID)
        try:
            claims = jwt.decode(
                proof.decode("ascii"), OctKey.import_key(self._key().encode()), algorithms=["HS256"]
            ).claims
            jwt.JWTClaimsRegistry(
                iss={"essential": True, "value": application_id},
                aud={"essential": True, "value": audience},
                domain={"essential": True, "value": domain},
                exp={"essential": True},
                iat={"essential": True},
                jti={"essential": True},
                payload={"essential": True},
                kind={"essential": True},
            ).validate(claims)
        except (JoseError, UnicodeDecodeError) as error:
            raise SecurityException(SecurityErrorCodes.INVALID, cause=error) from error
        token_domain = self._require_str_claim(claims, "domain")
        token_payload = self._require_str_claim(claims, "payload")
        self._require_str_claim(claims, "kind")
        if token_domain != domain or not hmac.compare_digest(
            token_payload, hashlib.sha256(payload).hexdigest()
        ):
            raise SecurityException(SecurityErrorCodes.INVALID)
        return claims

    @override
    async def issue(self, session: LoginSession, payload: bytes, *, audience: str) -> bytes:
        return self._issue(
            session,
            payload,
            audience,
            kind="session",
            digest=session.token_digest,
            family=session.family_id,
        )

    @override
    async def verify(
        self, proof: bytes, payload: bytes, *, application_id: str, domain: str, audience: str
    ) -> LoginSession:
        claims = self._verify(proof, payload, application_id, domain, audience)
        if claims["kind"] != "session":
            raise SecurityException(SecurityErrorCodes.INVALID)
        digest = self._require_str_claim(claims, "digest")
        family = self._require_str_claim(claims, "family")
        session = await self.tokens.resolve_session(
            digest, application_id=application_id, domain=domain
        )
        if session is None or session.family_id != family:
            raise SecurityException(SecurityErrorCodes.INVALID)
        return session

    @override
    async def issue_workload(
        self, identity: WorkloadIdentity, payload: bytes, *, audience: str, capability: str
    ) -> bytes:
        if capability not in identity.capabilities:
            raise SecurityException(
                SecurityErrorCodes.DENIED, detail=f"服务身份缺少该能力：{capability}"
            )
        return self._issue(
            identity,
            payload,
            audience,
            kind="workload",
            source=identity.audience,
            capability=capability,
        )

    @override
    async def verify_workload(
        self, proof: bytes, payload: bytes, *, application_id: str, domain: str, audience: str
    ) -> WorkloadMessage:
        claims = self._verify(proof, payload, application_id, domain, audience)
        if claims["kind"] != "workload":
            raise SecurityException(SecurityErrorCodes.INVALID)
        source = self._require_str_claim(claims, "source")
        capability = self._require_str_claim(claims, "capability")
        current = await self.workloads.authenticate(
            source,
            application_id=application_id,
            domain=domain,
            capability=capability,
        )
        identity = WorkloadIdentity(
            application_id=application_id,
            domain=domain,
            service_id=current.service_id,
            audience=audience,
            capabilities=frozenset({capability}),
            expires_at=datetime.fromtimestamp(claims["exp"], timezone.utc),
        )
        return WorkloadMessage(identity=identity, capability=capability)
