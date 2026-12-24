import gzip

import httpx
import pytest
from starlette.applications import Starlette
from starlette.responses import PlainTextResponse, StreamingResponse
from starlette.routing import Route

from framework.starter_web.middleware.response_compression_middleware import (
    ResponseCompressionMiddleware,
)

pytestmark = pytest.mark.unit

PAYLOAD = "compressible-response-body-" * 80


def _build_app():
    async def text_endpoint(request):
        return PlainTextResponse(PAYLOAD)

    async def stream_endpoint(request):
        request.scope.setdefault("state", {})["web_preserve_stream_length"] = True

        async def body():
            yield PAYLOAD.encode("utf-8")

        return StreamingResponse(
            body(),
            media_type="text/plain",
            headers={"Content-Length": str(len(PAYLOAD.encode("utf-8")))},
        )

    app = Starlette(
        routes=[
            Route("/text", text_endpoint),
            Route("/stream", stream_endpoint),
        ]
    )
    app.add_middleware(ResponseCompressionMiddleware, minimum_size=100)
    return app


@pytest.mark.parametrize(
    ("headers", "expect_gzip"),
    [
        ([], False),
        ([("Accept-Encoding", "")], False),
        ([("Accept-Encoding", "gzip")], True),
        ([("Accept-Encoding", "GZIP")], True),
        ([("Accept-Encoding", "deflate, gzip;q=0.8")], True),
        ([("Accept-Encoding", "*")], True),
        ([("Accept-Encoding", "*;q=0.5")], True),
        ([("Accept-Encoding", "gzip;q=0")], False),
        ([("Accept-Encoding", "gzip;q=0.0")], False),
        ([("Accept-Encoding", "gzip;q=0.000")], False),
        ([("Accept-Encoding", "gzip;q=0, *")], False),
        ([("Accept-Encoding", "*;q=0")], False),
        ([("Accept-Encoding", "identity;q=1, gzip;q=0.5")], False),
        ([("Accept-Encoding", "mygzip")], False),
        ([("Accept-Encoding", "gzip2")], False),
        ([("Accept-Encoding", "x-gzip")], False),
        ([("Accept-Encoding", "gzip;q=1.5")], False),
        ([("Accept-Encoding", "gzip;q=abc")], False),
        ([("Accept-Encoding", "gzip;q=0.1234")], False),
        ([("Accept-Encoding", "gzip;level=9")], False),
        ([("Accept-Encoding", "gzip"), ("Accept-Encoding", "gzip;q=0")], False),
        ([("Accept-Encoding", "br"), ("Accept-Encoding", "gzip;q=0.7")], True),
    ],
)
async def test_response_compression_negotiation(headers, expect_gzip):
    app = _build_app()
    transport = httpx.ASGITransport(app=app)
    async with httpx.AsyncClient(transport=transport, base_url="http://test") as client:
        # Disable httpx's default Accept-Encoding injection by using explicit raw headers
        request = client.build_request("GET", "/text", headers=headers)
        if not headers:
            request.headers.pop("accept-encoding", None)
        response = await client.send(request)

    assert response.status_code == 200
    assert response.text == PAYLOAD
    if expect_gzip:
        assert response.headers.get("content-encoding") == "gzip"
    else:
        assert "content-encoding" not in response.headers


async def test_stream_length_preservation_remains_intact_when_gzip_accepted():
    app = _build_app()
    transport = httpx.ASGITransport(app=app)
    async with httpx.AsyncClient(transport=transport, base_url="http://test") as client:
        response = await client.get("/stream", headers={"Accept-Encoding": "gzip"})
    assert response.status_code == 200
    assert response.text == PAYLOAD
    assert response.headers.get("content-length") == str(len(PAYLOAD.encode("utf-8")))
    # Body must remain raw uncompressed bytes when stream length preservation is enabled.
    with pytest.raises(gzip.BadGzipFile):
        gzip.decompress(response.content)
