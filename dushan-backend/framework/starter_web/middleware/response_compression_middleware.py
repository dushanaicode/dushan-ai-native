import re

from starlette.datastructures import Headers
from starlette.middleware.gzip import GZipMiddleware

from framework.starter_web.middleware.length_preserving_gzip_responder import (
    LengthPreservingGZipResponder,
)

_TOKEN_PATTERN = re.compile(r"^[!#$%&'*+\-.^_`|~0-9a-z]+$")
_QVALUE_PATTERN = re.compile(r"^(?:0(?:\.[0-9]{0,3})?|1(?:\.0{0,3})?)$")


class ResponseCompressionMiddleware(GZipMiddleware):
    """按 RFC 9110 编码与权重协商 GZip 压缩，保留定长流宿主策略。"""

    @staticmethod
    def _accepts_gzip(header_values: list[str]) -> bool:
        if not header_values:
            return False
        weights: dict[str, float] = {}
        for header in header_values:
            for item in header.split(","):
                entry = item.strip()
                if not entry:
                    continue
                parts = entry.split(";")
                coding = parts[0].strip().lower()
                if coding != "*" and _TOKEN_PATTERN.fullmatch(coding) is None:
                    return False
                if len(parts) == 1:
                    quality = 1.0
                elif len(parts) == 2:
                    param_name, separator, param_value = parts[1].strip().partition("=")
                    if not separator or param_name.strip().lower() != "q":
                        return False
                    raw_q = param_value.strip()
                    if _QVALUE_PATTERN.fullmatch(raw_q) is None:
                        return False
                    quality = float(raw_q)
                else:
                    return False
                if coding in weights:
                    existing = weights[coding]
                    weights[coding] = (
                        0.0 if (existing == 0.0 or quality == 0.0) else max(existing, quality)
                    )
                else:
                    weights[coding] = quality
        if "gzip" in weights:
            gzip_weight = weights["gzip"]
        elif "*" in weights:
            gzip_weight = weights["*"]
        else:
            gzip_weight = 0.0
        if gzip_weight <= 0.0:
            return False
        if "identity" in weights and weights["identity"] > gzip_weight:
            return False
        return True

    async def __call__(self, scope, receive, send):
        if scope["type"] == "http" and self._accepts_gzip(
            Headers(scope=scope).getlist("accept-encoding")
        ):
            responder = LengthPreservingGZipResponder(
                self.app, self.minimum_size, self.compresslevel, scope
            )
            await responder(scope, receive, send)
        else:
            await self.app(scope, receive, send)
