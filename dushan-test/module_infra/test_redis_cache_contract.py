import hashlib
import json
from types import SimpleNamespace
from unittest.mock import AsyncMock

import pytest
from starlette.requests import HTTPConnection

from fixtures.config_factory import ConfigFactory
from framework.starter_web.public import RequestContext
from module_infra.dal.cache.cache.cache_monitor_dao import CacheMonitorDAO


async def test_cache_scan_uses_decoded_client_keys_and_reports_truncation_cursor():
    calls = []

    async def scan(cursor=0, match="*", count=200):
        calls.append((cursor, match, count))
        if cursor == 0:
            return (17, ["group:中文", "a"])
        if cursor == 17:
            return (0, ["a", "z"])
        raise AssertionError(f"unexpected cursor {cursor}")

    dao = CacheMonitorDAO()
    dao.manager = SimpleNamespace(get_client=lambda name: SimpleNamespace(scan=scan))

    full = await dao.scan_all_keys_in_db("default")
    assert full.keys == ["a", "group:中文", "z"]
    assert full.cursor == "0"
    assert full.truncated is False
    assert full.limit == 5000

    first_page = await dao.scan_all_keys_in_db("default", max_keys=2)
    assert first_page.keys == ["a", "group:中文"]
    assert first_page.cursor == "17"
    assert first_page.truncated is True
    assert first_page.limit == 2

    second_page = await dao.scan_all_keys_in_db("default", max_keys=2, cursor=first_page.cursor)
    assert second_page.keys == ["a", "z"]
    assert second_page.cursor == "0"
    assert second_page.truncated is False
    assert second_page.limit == 2
    assert set(first_page.keys) | set(second_page.keys) == {"a", "group:中文", "z"}


@pytest.mark.parametrize(
    ("locale", "expected"),
    [("zh-CN", "不支持的类型: module-type"), ("en-US", "Unsupported Redis type: module-type")],
)
async def test_unsupported_redis_type_uses_request_language(infra_translator, locale, expected):
    client = SimpleNamespace(
        type=AsyncMock(return_value="module-type"), ttl=AsyncMock(return_value=60)
    )
    dao = CacheMonitorDAO()
    dao.manager = SimpleNamespace(get_client=lambda name: client)
    dao.translator = infra_translator
    connection = HTTPConnection(
        {"type": "http", "headers": [(b"accept-language", locale.encode())]}
    )
    with RequestContext.bind(connection, "test", "127.0.0.1"):
        detail = await dao.get_key_detail("default", "example")
        assert (detail.key_type, detail.value, detail.size) == ("module-type", expected, None)
        assert await dao.get_value("auth:token", "default") == "[redacted]"


@pytest.mark.parametrize(
    ("kind", "expected"),
    [
        ("string", "中文值"),
        ("hash", {"字段": "值"}),
        ("list", ["值"]),
        ("set", ["值"]),
        ("zset", [{"member": "值", "score": 1.0}]),
        ("stream", [{"id": "1-0", "fields": {"字段": "值"}}]),
    ],
)
async def test_cache_detail_uses_decoded_strings_and_preserves_stream_values(kind, expected):
    client = SimpleNamespace(
        type=AsyncMock(return_value=kind),
        ttl=AsyncMock(return_value=60),
        getrange=AsyncMock(return_value="中文值"),
        strlen=AsyncMock(return_value=9),
        hscan=AsyncMock(return_value=(0, {"字段": "值"})),
        hlen=AsyncMock(return_value=1),
        lrange=AsyncMock(return_value=["值"]),
        llen=AsyncMock(return_value=1),
        sscan=AsyncMock(return_value=(0, ["值"])),
        scard=AsyncMock(return_value=1),
        zrange=AsyncMock(return_value=[("值", 1.0)]),
        zcard=AsyncMock(return_value=1),
        xrange=AsyncMock(return_value=[("1-0", {"字段": "值"})]),
        xlen=AsyncMock(return_value=1),
    )
    dao = CacheMonitorDAO()
    dao.manager = SimpleNamespace(get_client=lambda name: client)
    detail = await dao.get_key_detail("default", "example")
    assert detail.key_type == kind
    assert detail.ttl == 60
    assert (detail.value if kind == "string" else json.loads(detail.value)) == expected
    redacted = await dao.get_key_detail("default", "auth:token")
    assert redacted.value == "[redacted]"


@pytest.mark.parametrize(
    ("key", "kind"),
    [
        ("system:qr_login:" + "a" * 64, "string"),
        ("captcha:login:challenge:" + "b" * 64, "hash"),
        ("auth:state:dushan:app-a:GITHUB:" + "c" * 64, "hash"),
        ("system:email_password_reset:" + "d" * 64, "string"),
        ("im:ws_reference:" + "e" * 64, "string"),
    ],
    ids=["qr_login", "captcha", "authorization_state", "email_password_reset", "im_ws_reference"],
)
async def test_cache_monitor_redacts_verification_values(key, kind):
    stored = {key: "private-cache-marker"}
    client = SimpleNamespace(
        type=AsyncMock(return_value=kind),
        ttl=AsyncMock(return_value=60),
        getrange=AsyncMock(side_effect=lambda name, start, end: stored[name][start : end + 1]),
        strlen=AsyncMock(return_value=len(stored[key])),
        hscan=AsyncMock(side_effect=lambda name, count: (0, {"payload": stored[name]})),
        hlen=AsyncMock(return_value=1),
    )
    dao = CacheMonitorDAO()
    dao.manager = SimpleNamespace(get_client=lambda name: client)

    detail = await dao.get_key_detail("default", key)
    assert detail.value == "[redacted]"
    assert detail.size is None
    assert (detail.key, detail.key_type, detail.ttl, detail.db_name) == (key, kind, 60, "default")
    assert stored[key] not in detail.model_dump_json()
    assert await dao.get_value(key, "default") == "[redacted]"
    client.getrange.assert_not_awaited()
    client.strlen.assert_not_awaited()
    client.hscan.assert_not_awaited()
    client.hlen.assert_not_awaited()


@pytest.mark.parametrize(
    ("suffix", "kind"),
    [
        ("stream:sms:send", "stream"),
        ("delay:system.mail.send", "zset"),
        ("retry:system.sms.send", "stream"),
        ("dlq:system.mail.send", "stream"),
    ],
    ids=["stream", "delay", "retry", "dlq"],
)
async def test_cache_monitor_redacts_mq_runtime_values(suffix, kind):
    models = ConfigFactory.values()["config"]["models"]
    application_key = hashlib.sha256(models["security"]["application_id"].encode()).hexdigest()[:16]
    key = f"mq:{models['mq']['namespace']}.{application_key}:{suffix}"
    envelope = {"payload": "invalid-mq-payload", "proof": "invalid-mq-proof"}
    body = json.dumps(
        {"envelope": envelope, "replayable": True} if suffix.startswith("dlq:") else envelope
    )
    client = SimpleNamespace(
        type=AsyncMock(return_value=kind),
        ttl=AsyncMock(return_value=60),
        xrange=AsyncMock(return_value=[("1-0", {"body": body})]),
        xlen=AsyncMock(return_value=1),
        zrange=AsyncMock(return_value=[(body, 1.0)]),
        zcard=AsyncMock(return_value=1),
    )
    dao = CacheMonitorDAO()
    dao.manager = SimpleNamespace(get_client=lambda name: client)

    detail = await dao.get_key_detail("default", key)
    assert detail.value == "[redacted]"
    assert detail.size is None
    assert (detail.key, detail.key_type, detail.ttl, detail.db_name) == (key, kind, 60, "default")
    response = detail.model_dump_json()
    assert envelope["payload"] not in response
    assert envelope["proof"] not in response
    assert await dao.get_value(key, "default") == "[redacted]"
    client.xrange.assert_not_awaited()
    client.xlen.assert_not_awaited()
    client.zrange.assert_not_awaited()
    client.zcard.assert_not_awaited()


def _make_cache_service_with_two_dbs():
    from framework.common.page import PageSettings
    from module_infra.controller.admin.cache.vo.cache.cache_key_scan_resp_vo import (
        CacheKeyScanRespVO,
    )
    from module_infra.service.cache.cache_service_impl import CacheServiceImpl

    service = CacheServiceImpl()
    service.settings = SimpleNamespace(
        clients=(
            SimpleNamespace(name="default", db=0),
            SimpleNamespace(name="secondary", db=13),
        )
    )
    service.monitor = SimpleNamespace(
        flush_db=AsyncMock(return_value=True),
        delete_keys=AsyncMock(return_value=1),
        delete_raw_key=AsyncMock(return_value=1),
        scan_all_keys_in_db=AsyncMock(
            return_value=CacheKeyScanRespVO(
                keys=["shared:key"], cursor="0", truncated=False, limit=5000
            )
        ),
        scan_keys=AsyncMock(
            return_value=CacheKeyScanRespVO(
                keys=["system:role:1"], cursor="42", truncated=True, limit=1
            )
        ),
        get_key_detail=AsyncMock(
            side_effect=lambda db_name, key: SimpleNamespace(
                key=key,
                key_type="string",
                ttl=60,
                db_name=db_name,
                value=f"value-in-{db_name}",
                size=10,
            )
        ),
        get_value=AsyncMock(return_value="group-val"),
    )
    service.cache = SimpleNamespace(delete_all=AsyncMock(return_value=3))
    role_key = SimpleNamespace(
        key="system:role",
        client_name="secondary",
        remark="角色缓存",
    )
    service.registry = SimpleNamespace(
        get_all=lambda: {"system:role": role_key},
        find=lambda name: role_key if name == "system:role" else None,
    )
    service.pages = PageSettings(**ConfigFactory.values()["page"])
    return service


async def test_clear_all_caches_targets_single_configured_db_and_preserves_other_dbs():
    from framework.common.exception import IllegalArgumentException

    service = _make_cache_service_with_two_dbs()

    with pytest.raises(TypeError):
        await service.clear_all_caches()  # type: ignore[call-arg]

    for invalid_db in ("", "   ", "unknown"):
        with pytest.raises(IllegalArgumentException):
            await service.clear_all_caches(invalid_db)
    service.monitor.flush_db.assert_not_awaited()

    await service.clear_all_caches("default")
    service.monitor.flush_db.assert_awaited_once_with("default")


async def test_clear_cache_by_key_targets_single_configured_db_and_returns_real_count():
    from framework.common.exception import IllegalArgumentException

    service = _make_cache_service_with_two_dbs()

    with pytest.raises(TypeError):
        await service.clear_cache_by_key("shared:key")  # type: ignore[call-arg]

    for invalid_db, key in (
        ("", "shared:key"),
        ("   ", "shared:key"),
        ("unknown", "shared:key"),
        ("default", ""),
    ):
        with pytest.raises(IllegalArgumentException):
            await service.clear_cache_by_key(invalid_db, key)
    service.monitor.delete_raw_key.assert_not_awaited()

    deleted = await service.clear_cache_by_key("default", "shared:key")
    assert deleted == 1
    service.monitor.delete_raw_key.assert_awaited_once_with("default", "shared:key")

    service.monitor.delete_raw_key.return_value = 0
    missed = await service.clear_cache_by_key("default", "shared:*")
    assert missed == 0
    assert await service.clear_cache_by_name("system:role") == 3


async def test_cache_service_validates_target_db_and_binds_db_name_in_responses():
    from framework.common.exception import IllegalArgumentException

    service = _make_cache_service_with_two_dbs()

    for invalid_db in ("", "   ", "unknown"):
        with pytest.raises(IllegalArgumentException):
            await service.scan_db_keys(invalid_db)
        with pytest.raises(IllegalArgumentException):
            await service.get_key_detail(invalid_db, "shared:key")
        with pytest.raises(IllegalArgumentException):
            await service.delete_key(invalid_db, "shared:key")

    with pytest.raises(IllegalArgumentException):
        await service.get_key_detail("default", "")
    with pytest.raises(IllegalArgumentException):
        await service.delete_key("default", "")

    service.monitor.scan_all_keys_in_db.assert_not_awaited()
    service.monitor.get_key_detail.assert_not_awaited()
    service.monitor.delete_raw_key.assert_not_awaited()

    detail = await service.get_key_detail("secondary", "shared:key")
    assert detail.db_name == "secondary"
    assert detail.key == "shared:key"

    names_page = await service.get_cache_names()
    assert len(names_page.items) == 1
    assert names_page.items[0].cache_name == "system:role"
    assert names_page.items[0].db_name == "secondary"

    group_value = await service.get_cache_value("system:role", "system:role:1")
    assert group_value.cache_name == "system:role"
    assert group_value.cache_key == "system:role:1"
    assert group_value.db_name == "secondary"

    from module_infra.controller.admin.cache.vo.cache.cache_keys_req_vo import CacheKeysReqVO

    keys_page = await service.get_cache_keys(
        "system:role", CacheKeysReqVO(key_prefix="system:role", cursor="0", limit=1)
    )
    assert keys_page.items == ["system:role:1"]
    assert keys_page.truncated is True
    assert keys_page.cursor == "42"
    assert keys_page.limit == 1


async def test_cache_monitor_routes_reject_missing_target_or_confirmation():
    from fastapi import FastAPI
    from httpx import ASGITransport, AsyncClient

    from module_infra.controller.admin.cache.cache_monitor_controller import (
        cache_monitor_controller,
    )
    from module_infra.controller.admin.cache.vo.cache.cache_key_scan_resp_vo import (
        CacheKeyScanRespVO,
    )
    from module_infra.service.cache.cache_service import CacheService

    stub_service = SimpleNamespace(
        clear_all_caches=AsyncMock(),
        clear_cache_by_key=AsyncMock(return_value=1),
        clear_cache_by_name=AsyncMock(return_value=2),
        delete_key=AsyncMock(return_value=True),
        get_key_detail=AsyncMock(),
        scan_db_keys=AsyncMock(
            return_value=CacheKeyScanRespVO(keys=["k1"], cursor="9", truncated=True, limit=1)
        ),
    )
    app = FastAPI()
    app.include_router(cache_monitor_controller)
    app.state.application_context = SimpleNamespace(
        container=SimpleNamespace(
            get=lambda target: stub_service if target is CacheService else None
        )
    )

    async with AsyncClient(
        transport=ASGITransport(app=app), base_url="http://testserver"
    ) as client:
        for params in (
            {},
            {"dbName": "default"},
            {"dbName": "default", "confirmation": "WRONG"},
            {"dbName": "   ", "confirmation": "CLEAR"},
        ):
            resp = await client.delete("/cache/monitor/clear-cache-all", params=params)
            assert resp.status_code == 422, (params, resp.text)
        stub_service.clear_all_caches.assert_not_awaited()

        ok_resp = await client.delete(
            "/cache/monitor/clear-cache-all",
            params={"dbName": "default", "confirmation": "CLEAR"},
        )
        assert ok_resp.status_code == 200, ok_resp.text
        stub_service.clear_all_caches.assert_awaited_once_with("default")

        for params in (
            {"cacheKey": "shared:key"},
            {"dbName": "   ", "cacheKey": "shared:key"},
            {"dbName": "default", "cacheKey": ""},
            {"dbName": "default", "cacheKeyPattern": "shared:key"},
        ):
            resp = await client.delete("/cache/monitor/clear-cache-key", params=params)
            assert resp.status_code == 422, (params, resp.text)
        stub_service.clear_cache_by_key.assert_not_awaited()

        ok_key_resp = await client.delete(
            "/cache/monitor/clear-cache-key",
            params={"dbName": "secondary", "cacheKey": "shared:key"},
        )
        assert ok_key_resp.status_code == 200, ok_key_resp.text
        assert ok_key_resp.json()["data"] == 1
        stub_service.clear_cache_by_key.assert_awaited_once_with("secondary", "shared:key")

        name_resp = await client.delete(
            "/cache/monitor/clear-cache-name",
            params={"keyPrefix": "system:role"},
        )
        assert name_resp.status_code == 200, name_resp.text
        assert name_resp.json()["data"] == 2

        for bad_scan in (
            {"dbName": "default", "cursor": "abc"},
            {"dbName": "default", "cursor": "-1"},
            {"dbName": "default", "limit": 0},
            {"dbName": "default", "limit": 5001},
        ):
            bad_resp = await client.get("/cache/monitor/db-keys", params=bad_scan)
            assert bad_resp.status_code == 422, (bad_scan, bad_resp.text)

        scan_resp = await client.get(
            "/cache/monitor/db-keys",
            params={"dbName": "default", "pattern": "*", "cursor": "0", "limit": 1},
        )
        assert scan_resp.status_code == 200, scan_resp.text
        assert scan_resp.json()["data"] == {
            "keys": ["k1"],
            "cursor": "9",
            "truncated": True,
            "limit": 1,
        }
        stub_service.scan_db_keys.assert_awaited_once_with("default", "*", cursor="0", limit=1)


async def test_cache_monitor_dao_requires_explicit_client_name():
    dao = CacheMonitorDAO()
    with pytest.raises(TypeError):
        await dao.flush_db()  # type: ignore[call-arg]
    with pytest.raises(TypeError):
        await dao.delete_keys(["a"])  # type: ignore[call-arg]
    with pytest.raises(TypeError):
        await dao.scan_keys("*")  # type: ignore[call-arg]
    with pytest.raises(TypeError):
        await dao.get_value("a")  # type: ignore[call-arg]


def test_build_monitor_info_rejects_missing_or_invalid_command_stat_metrics():
    from framework.common.exception import ServiceException
    from module_infra.convert.cache.cache_convert import CacheConvert
    from module_infra.definitions.constants.error_code_constants import ErrorCodeConstants

    zero_result = CacheConvert.build_monitor_info(
        {"redis_version": "7"},
        0,
        {
            "cmdstat_get": {"calls": 0, "usec": 0},
            "cmdstat_set": {"calls": "0", "usec": "0"},
        },
    )
    assert [(item.command, item.calls, item.usec) for item in zero_result.command_stats] == [
        ("get", 0, 0),
        ("set", 0, 0),
    ]

    invalid_inputs = [
        {"cmdstat_get": {"usec": 10}},
        {"cmdstat_get": {"calls": 10}},
        {"cmdstat_get": {}},
        {"cmdstat_get": {"calls": None, "usec": 10}},
        {"cmdstat_get": {"calls": 10, "usec": None}},
        {"cmdstat_get": {"calls": True, "usec": 10}},
        {"cmdstat_get": {"calls": 10, "usec": False}},
        {"cmdstat_get": {"calls": "bad", "usec": 10}},
        {"cmdstat_get": {"calls": -1, "usec": 10}},
        {"cmdstat_get": {"calls": 10, "usec": -5}},
        {"cmdstat_get": "not-a-mapping"},
    ]
    for bad_stats in invalid_inputs:
        with pytest.raises(ServiceException) as exc_info:
            CacheConvert.build_monitor_info({"redis_version": "7"}, 1, bad_stats)  # type: ignore[arg-type]
        assert exc_info.value.error_code == ErrorCodeConstants.CACHE_GET_MONITOR_INFO_ERROR


async def test_get_cache_monitor_info_fails_when_command_stats_missing_metrics():
    from framework.common.exception import ServiceException
    from module_infra.definitions.constants.error_code_constants import ErrorCodeConstants

    service = _make_cache_service_with_two_dbs()
    service.monitor.get_redis_info = AsyncMock(return_value={"redis_version": "7"})
    service.monitor.get_db_size = AsyncMock(return_value=12)
    service.monitor.get_command_stats = AsyncMock(return_value={"cmdstat_get": {"usec": 42}})

    with pytest.raises(ServiceException) as exc_info:
        await service.get_cache_monitor_info()
    assert exc_info.value.error_code == ErrorCodeConstants.CACHE_GET_MONITOR_INFO_ERROR
