import json
import os
from collections import namedtuple
from typing import Any

import pytest

from fixtures.config_factory import ConfigFactory
from framework.starter_cache.config.cache_settings import CacheSettings

# 单个用例的操作句柄：已进入执行边界的 CacheHandler、本轮键声明模块和运行中的应用。
CacheCase = namedtuple("CacheCase", "cache keys app")


def _parse_redis_endpoint(source: str, name: str) -> dict[str, Any]:
    if not isinstance(source, str) or not source.strip():
        raise ValueError(f"{name} 显式设置时不能为空字符串")
    try:
        parsed = json.loads(source)
    except json.JSONDecodeError:
        raise ValueError(f"{name} 不是合法的 JSON") from None
    if not isinstance(parsed, dict) or len(parsed) == 0:
        raise ValueError(f"{name} 必须为非空 JSON 对象")
    if "host" not in parsed or not isinstance(parsed["host"], str) or not parsed["host"].strip():
        raise ValueError(f"{name} 缺少非空 host")
    if (
        "port" not in parsed
        or isinstance(parsed["port"], bool)
        or not isinstance(parsed["port"], int)
        or not (1 <= parsed["port"] <= 65535)
    ):
        raise ValueError(f"{name} 缺少有效整数端口 port（1..65535）")
    return parsed


def load_redis_endpoint(name: str) -> dict[str, Any] | None:
    """未声明独立实例时才允许跳过，显式配置须提供有效的地址和端口。"""
    if name not in os.environ:
        return None
    return _parse_redis_endpoint(os.environ[name], name)


def load_redis_target(raw: str | None = None) -> dict[str, Any] | None:
    """读取应用缓存配置。托管 Redis 由持锁入口注入，直接运行 pytest 仅支持独立实例。"""
    source = (
        os.environ["DUSHAN_CACHE_TEST_REDIS"]
        if raw is None and "DUSHAN_CACHE_TEST_REDIS" in os.environ
        else raw
    )
    if source is None:
        return None
    parsed = _parse_redis_endpoint(source, "DUSHAN_CACHE_TEST_REDIS")
    if "resource_root" in parsed or "run_id" in parsed:
        raise ValueError("托管 Redis 必须由 PowerShell 测试入口校验并持有租约")
    if (
        "clients" not in parsed
        or not isinstance(parsed["clients"], list)
        or len(parsed["clients"]) == 0
    ):
        raise ValueError("DUSHAN_CACHE_TEST_REDIS 缺少非空 clients 数组")
    for index, client in enumerate(parsed["clients"]):
        if not isinstance(client, dict):
            raise ValueError(f"DUSHAN_CACHE_TEST_REDIS.clients[{index}] 必须为对象")
        if (
            "name" not in client
            or not isinstance(client["name"], str)
            or not client["name"].strip()
        ):
            raise ValueError(f"DUSHAN_CACHE_TEST_REDIS.clients[{index}] 缺少非空 name")
        if (
            "db" not in client
            or isinstance(client["db"], bool)
            or not isinstance(client["db"], int)
            or not (0 <= client["db"] <= 15)
        ):
            raise ValueError(
                f"DUSHAN_CACHE_TEST_REDIS.clients[{index}] 缺少有效整数库号 db（0..15）"
            )
    return parsed


# 真实 Redis 连接由运行脚本注入；没有实例时整组用例跳过，不使用内存假实现。
REDIS_TARGET = load_redis_target()

requires_redis = pytest.mark.skipif(REDIS_TARGET is None, reason="需要真实 Redis 实例")

# 容器源码在临时模块里生成，保证键声明经过真实的模块扫描而不是测试内联构造。
KEY_CONTAINER_SOURCE = """
from framework.starter_cache.model.cache_key import CacheKey
from framework.starter_cache.model.cache_key_container import CacheKeyContainer
from framework.starter_scanner.decorators.scanner_decorator import scanner


@scanner
class TestCacheKeys(CacheKeyContainer):
    ITEM = CacheKey(key="{prefix}:item", remark="测试条目", client_name="default")
    SHORT = CacheKey(
        key="{prefix}:short", remark="带默认过期的测试键", client_name="default",
        default_ttl_seconds=1,
    )
    SECOND = CacheKey(key="{prefix}:second", remark="第二个客户端", client_name="second")
"""


def redis_values(**overrides) -> dict:
    """按已校验的真实实例生成 cache 配置分组；实连模式缺目标直接报错，禁止回退默认地址。"""
    if REDIS_TARGET is None:
        raise RuntimeError("实连缓存配置缺少真实 Redis 目标 DUSHAN_CACHE_TEST_REDIS")
    values = ConfigFactory.values()["config"]["models"]["cache"]
    values.update(enabled=True, **REDIS_TARGET)
    values.update(overrides)
    return values


def cache_settings(**overrides) -> CacheSettings:
    """构造真实配置模型，供不需要真实 Redis 连接的纯模型用例使用。"""
    values = ConfigFactory.values()["config"]["models"]["cache"]
    values.update(enabled=True)
    if REDIS_TARGET is not None:
        values.update(REDIS_TARGET)
    values.update(overrides)
    return CacheSettings.model_validate(values)


def app_values(cache: dict, **extra) -> dict:
    """组装 StarterServer.create_app 需要的配置层，默认关闭横幅减少噪声。"""
    values = {"config": {"models": {"cache": cache}}, "banner": {"enabled": False}}
    values.update(extra)
    return values


async def clear_prefix(client, prefix: str) -> None:
    """只清理本用例前缀相关的键，不做 FLUSHDB，避免影响共享实例上的其他数据。"""
    keys = [key async for key in client.scan_iter(match=f"*{prefix}*", count=500)]
    if keys:
        await client.delete(*keys)


# DAO 子类必须经过真实扫描与容器装配，才能验证基类的注入字段在子类上生效。
DAO_SOURCE = """
from framework.starter_cache.repository.base_cache_dao import BaseCacheDAO
from framework.starter_di.decorators.components import dao

from {package}.keys import TestCacheKeys


@dao
class ItemCacheDAO(BaseCacheDAO):
    def __init__(self) -> None:
        super().__init__(TestCacheKeys.ITEM)
"""
