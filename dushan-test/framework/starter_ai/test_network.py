import asyncio
import socket
import ssl
from datetime import UTC, datetime, timedelta
from ipaddress import ip_network

import httpx
import pytest
from cryptography import x509
from cryptography.hazmat.primitives import hashes, serialization
from cryptography.hazmat.primitives.asymmetric import ec

from framework.starter_ai.core.ai_network_guard import AiNetworkGuard
from framework.starter_ai.core.model_client import ModelClient
from framework.starter_ai.public import AiErrorCodes, AiException


@pytest.mark.parametrize(
    "url",
    [
        "https://127.0.0.1",
        "https://[::1]",
        "https://[::ffff:127.0.0.1]",
        "http://8.8.8.8/v1",
        "https://169.254.169.254",
        "https://168.63.129.16",
        "https://100.100.100.200",
        "https://0.0.0.0",
        "https://192.0.2.5",
        "https://[fe80::1]",
        "https://[ff02::1]",
        "https://[2002:7f00:1::]",
        "https://[64:ff9b::7f00:1]",
        "https://224.1.1.1",
        "https://192.168.1.1",
        "https://[::ffff:10.0.0.1]",
        "https://[fd00::1]",
        "https://[::]",
        "https://demo@host.test",
        "https://demo:fake@host.test",
        "https://host.test/a?",
        "https://host.test/#",
        "https://host.test:0",
        "https://host.test:99999",
        "https://host.test:",
        "https://host.test/o//v1",
        r"https://host.test\v1",
        "https://host.test/v1/../v2",
        "https://host.test/%2F",
        "https://host.test/%2e.",
        "https://host.test/\n",
        "https://*.test",
        "ftp://host.test",
        "file:///x",
    ],
)
async def test_no_private_network_or_ambiguous_urls(url, monkeypatch):
    async def unexpected(*args, **kwargs):
        pytest.fail("拒绝的 URL 不应做域名查询")

    monkeypatch.setattr(asyncio.get_running_loop(), "getaddrinfo", unexpected)
    with pytest.raises(AiException) as exc:
        await AiNetworkGuard([]).addresses(AiNetworkGuard.base_url(url))
    assert exc.value.error_code == AiErrorCodes.DESTINATION_DENIED


@pytest.mark.parametrize(
    ("origin", "address"),
    [
        ("http://10.1.2.3", "10.1.2.3"),
        ("https://[fd00::f]:9443", "fd00::f"),
        ("https://[::ffff:ac10:1]", "172.16.0.1"),
        ("https://192.168.1.1", "192.168.1.1"),
    ],
)
async def test_explicit_private_origin_only(origin, address):
    guard = AiNetworkGuard([origin])
    url = guard.base_url(origin + "/api/v1/")
    addresses = await guard.addresses(url)
    assert str(url) == origin + "/api/v1" and addresses == (address,)
    with pytest.raises(AiException):
        await guard.addresses(url.copy_with(port=8123))


@pytest.mark.parametrize("ip", ["127.0.0.1", "169.254.169.254", "8.8.8.8", "[fe80::1]"])
async def test_private_origin_cannot_expand_trust(ip):
    origin = "https://" + ip
    with pytest.raises(AiException):
        await AiNetworkGuard([origin]).addresses(AiNetworkGuard.base_url(origin))


@pytest.mark.parametrize(
    ("private", "addresses"),
    [
        (True, ["8.8.8.8"]),
        (True, ["10.0.0.1", "8.8.8.8"]),
        (False, ["8.8.8.8", "::ffff:10.0.0.1"]),
        (False, ["8.8.8.8", "::1"]),
        (False, []),
    ],
)
async def test_reject_mixed_resolution(private, addresses, monkeypatch):
    async def records(host, port, **kwargs):
        return [(socket.AF_INET6, socket.SOCK_STREAM, 6, "", (ip, 443)) for ip in addresses]

    monkeypatch.setattr(asyncio.get_running_loop(), "getaddrinfo", records)
    origin = "https://inference.test"
    with pytest.raises(AiException):
        await AiNetworkGuard([origin] if private else []).addresses(
            AiNetworkGuard.base_url(origin + "/v1")
        )


async def test_pin_exact_host_sni_and_change_pools_on_resolution(client, spi, monkeypatch):
    replies = iter(["8.8.8.8", "8.8.8.8", "1.1.1.1", "1.1.1.1", "10.0.0.1"])
    resolutions = []

    async def records(host, port, **kwargs):
        resolutions.append(host)
        return [(socket.AF_INET, socket.SOCK_STREAM, 6, "", (next(replies), 443))]

    monkeypatch.setattr(asyncio.get_running_loop(), "getaddrinfo", records)
    sent = []

    async def send(self, request, *, stream):
        assert stream and not self.follow_redirects and not self.trust_env
        sent.append((self, request))
        return httpx.Response(
            200,
            request=request,
            headers={"content-type": "text/event-stream"},
            stream=httpx.ByteStream(b"test"),
        )

    monkeypatch.setattr(httpx.AsyncClient, "send", send)
    origin = await client.validate_base_url("HTTPS://INFERENCE.TEST:443/v1/")
    assert origin == "https://inference.test/v1"

    async def invoke(base):
        target = spi.target.model_copy(update={"base_url": base})
        request = httpx.Request(
            "POST",
            base + "/chat/completions",
            json={},
            headers={
                "Host": "wrong",
                "Authorization": "wrong",
                "Cookie": "wrong",
                "Accept-Encoding": "gzip",
                "X-Test": "1",
            },
        )
        return [block async for block in client.stream(target, request)]

    assert await invoke(origin) == [b"test"]
    await invoke(origin)
    await invoke("https://second.test/api")
    assert sent[0][0].is_closed and sent[1][0] != sent[2][0]
    assert [req.url.host for _, req in sent] == ["8.8.8.8", "1.1.1.1", "1.1.1.1"]
    for (pool, request), name in zip(sent, resolutions[1:], strict=True):
        assert request.headers["host"] == name == request.extensions["sni_hostname"]
        assert request.headers["authorization"] == "Bearer synthetic"
        assert request.headers["x-test"] == "1" and request.headers["accept-encoding"] == "identity"
        assert "cookie" not in request.headers
    assert client._ssl.check_hostname and client._ssl.verify_mode == ssl.CERT_REQUIRED
    with pytest.raises(AiException):
        await invoke(origin)
    assert len(resolutions) == 5 and len(sent) == 3
    assert not sent[1][0].is_closed and not sent[2][0].is_closed


async def test_custom_protocol_cannot_forward_authorization_to_other_host(client, spi):
    target = spi.target.model_copy(update={"base_url": "https://8.8.8.8/api"})
    request = httpx.Request("POST", "https://1.1.1.1/api/chat/completions")
    with pytest.raises(AiException) as exc:
        await anext(client.stream(target, request))
    assert exc.value.error_code.code == 1022001


async def test_local_tls_hostname_checked_before_http(tmp_path, settings, spi, monkeypatch):
    # 仅此测试把临时自签证书加入该客户端的信任库，另一个域名仍应失败。
    key = ec.generate_private_key(ec.SECP256R1())
    subject = x509.Name([x509.NameAttribute(x509.NameOID.COMMON_NAME, "inference.test")])
    now = datetime.now(UTC)
    cert = (
        x509.CertificateBuilder()
        .subject_name(subject)
        .issuer_name(subject)
        .public_key(key.public_key())
        .serial_number(x509.random_serial_number())
        .not_valid_before(now - timedelta(minutes=1))
        .not_valid_after(now + timedelta(hours=1))
        .add_extension(
            x509.SubjectAlternativeName([x509.DNSName("inference.test")]), critical=False
        )
        .sign(key, hashes.SHA256())
    )
    pem = cert.public_bytes(serialization.Encoding.PEM)
    pair = tmp_path / "mock-server.pem"
    pair.write_bytes(
        pem
        + key.private_bytes(
            serialization.Encoding.PEM,
            serialization.PrivateFormat.PKCS8,
            serialization.NoEncryption(),
        )
    )
    context = ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
    context.load_cert_chain(pair)
    names = []
    context.set_servername_callback(lambda sslobj, name, ctx: names.append(name))
    hosts = []

    async def serve(reader, writer):
        headers = await reader.readuntil(b"\r\n\r\n")
        hosts.append(
            next(line for line in headers.splitlines() if line.lower().startswith(b"host:"))
        )
        writer.write(
            b"HTTP/1.1 200 OK\r\nContent-Type: text/event-stream\r\nContent-Length: 2\r\nConnection: close\r\n\r\nok"
        )
        await writer.drain()
        writer.close()

    async def resolve(host, port, **kwargs):
        assert host in {"inference.test", "other.test"}
        return [(socket.AF_INET, socket.SOCK_STREAM, 6, "", ("127.0.0.1", port))]

    monkeypatch.setattr(asyncio.get_running_loop(), "getaddrinfo", resolve)
    monkeypatch.setattr(
        AiNetworkGuard, "_private", (*AiNetworkGuard._private, ip_network("127.0.0.1/32"))
    )
    origins = ["https://inference.test:45341", "https://other.test:45341"]
    client = ModelClient(settings.model_copy(update={"private_origins": origins}))
    await client.open()
    client._ssl.load_verify_locations(cadata=pem.decode("ascii"))

    async def invoke(origin):
        target = spi.target.model_copy(update={"base_url": origin})
        request = httpx.Request("POST", origin + "/chat/completions", json={})
        return [part async for part in client.stream(target, request)]

    try:
        async with await asyncio.start_server(serve, "127.0.0.1", 45341, ssl=context):
            async with asyncio.timeout(5):
                assert await invoke(origins[0]) == [b"ok"]
                with pytest.raises(AiException) as exc:
                    await invoke(origins[1])
        assert exc.value.error_code == AiErrorCodes.UPSTREAM_FAILED
        assert names == ["inference.test", "other.test"] and hosts == [
            b"Host: inference.test:45341"
        ]
    finally:
        await client.close()


@pytest.mark.parametrize("change", ["cancel", "failure", "changed"])
async def test_inflight_response_survives_second_resolution(
    client, spi, server, monkeypatch, change
):
    target = spi.target
    request = httpx.Request("POST", target.base_url + "/chat/completions", json={})
    server.enqueue(b"abc", stall=True)
    first = client.stream(target, request)
    async with asyncio.timeout(3):
        assert await anext(first) == b"abc"
        await server.waiting.wait()
        (writer,) = server.writers
        resolving = asyncio.Event()

        async def lookup(url):
            resolving.set()
            if change == "cancel":
                await asyncio.Future()
            if change == "failure":
                raise AiException(AiErrorCodes.DESTINATION_DENIED)
            return ("127.0.0.1", "127.0.0.2")

        with monkeypatch.context() as patch:
            patch.setattr(client._guard, "addresses", lookup)
            if change == "changed":
                server.enqueue(b"other")
                assert [chunk async for chunk in client.stream(target, request)] == [b"other"]
                assert server.connections == 2
            else:
                second = asyncio.create_task(anext(client.stream(target, request)))
                await resolving.wait()
                if change == "cancel":
                    second.cancel()
                with pytest.raises(asyncio.CancelledError if change == "cancel" else AiException):
                    await second

        writer.write(b"3\r\ndef\r\n0\r\n\r\n")
        await writer.drain()
        assert [chunk async for chunk in first] == [b"def"]
        if change == "changed":
            await server.disconnected.wait()
        else:
            assert not server.disconnected.is_set()


@pytest.mark.parametrize(
    "status,expected",
    [
        (401, 1022014),
        (429, 1022015),
        (400, 1022016),
        (500, 1022002),
        (None, 1022002),
        ("dns", 1022002),
    ],
)
async def test_upstream_warning_never_reads_body_or_logs_request(
    client, spi, server, monkeypatch, status, expected
):
    from loguru import logger

    class PrivateBody(httpx.AsyncByteStream):
        async def __aiter__(self):
            raise AssertionError("upstream error body was read")
            yield b""

    async def send(self, request, *, stream):
        assert stream
        if status is None:
            raise httpx.ConnectError("sensitive failure")
        return httpx.Response(status, request=request, stream=PrivateBody())

    if status == "dns":

        async def unresolved(*args, **kwargs):
            raise socket.gaierror("sensitive failure")

        monkeypatch.setattr(asyncio.get_running_loop(), "getaddrinfo", unresolved)
    monkeypatch.setattr(httpx.AsyncClient, "send", send)
    records = []
    sink = logger.add(records.append, filter=ModelClient.__module__, level="WARNING")
    try:
        target = spi.target
        request = httpx.Request(
            "POST", target.base_url + "/private-path", json={"input": "private-text"}
        )
        with pytest.raises(AiException) as error:
            async for _ in client.stream(target, request):
                pytest.fail("unexpected success")
    finally:
        logger.remove(sink)
    assert error.value.error_code.code == expected
    (warning,) = records
    assert warning.record["level"].name == "WARNING"
    message = warning.record["message"]
    expected_detail = {None: "ConnectError", "dns": "gaierror"}.get(status, str(status))
    assert "inference.test" in message and expected_detail in message
    for secret in (
        "private-path",
        "sensitive failure",
        "private-text",
        "Authorization",
        target.credential.get_secret_value(),
    ):
        assert secret not in message
