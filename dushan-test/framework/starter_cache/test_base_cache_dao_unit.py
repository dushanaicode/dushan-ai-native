from __future__ import annotations

from types import SimpleNamespace
from unittest.mock import AsyncMock

import pytest

from framework.starter_cache.definitions.enums.cache_generation_state_enum import (
    CacheGenerationStateEnum,
)
from framework.starter_cache.model.cache_generation_state import CacheGenerationState
from framework.starter_cache.public import BaseCacheDAO, CacheKey
from module_member.dal.cache.member_cache_key_constants import MemberCacheKeyConstants
from module_member.dal.cache.segment.member_segment_cache_dao import MemberSegmentCacheDAO

pytestmark = [pytest.mark.unit, pytest.mark.asyncio]


class _SampleCacheDAO(BaseCacheDAO):
    def __init__(self) -> None:
        super().__init__(
            CacheKey(
                key="sample:item",
                remark="单测样例缓存键",
                client_name="default",
                default_ttl_seconds=60,
            )
        )


def _make_snapshot(generation_key: str, version: int) -> tuple[CacheGenerationState, ...]:
    return (
        CacheGenerationState(
            generation_key=generation_key,
            epoch="epoch-1",
            version=version,
            state=CacheGenerationStateEnum.FINALIZED,
        ),
    )


async def test_base_cache_dao_exposes_generation_and_publish_proxies():
    """验证 BaseCacheDAO 公开代理 capture_generation 与 publish_loaded_value。"""
    snapshot = _make_snapshot("sample:item:gen", 1)
    handler = SimpleNamespace(
        capture_generation=AsyncMock(return_value=snapshot),
        publish_loaded_value=AsyncMock(return_value=True),
    )
    dao = _SampleCacheDAO()
    dao._cache_handler = handler

    captured = await dao.capture_generation()
    assert captured == snapshot
    handler.capture_generation.assert_awaited_once_with(dao.cache_key)

    published_default = await dao.publish_loaded_value("42", {"ok": True}, snapshot)
    assert published_default is True
    handler.publish_loaded_value.assert_awaited_once_with(
        dao.cache_key, "42", {"ok": True}, snapshot, None
    )

    handler.publish_loaded_value.reset_mock()
    handler.publish_loaded_value.return_value = False
    published_with_ttl = await dao.publish_loaded_value("42", {"ok": True}, snapshot, 120)
    assert published_with_ttl is False
    handler.publish_loaded_value.assert_awaited_once_with(
        dao.cache_key, "42", {"ok": True}, snapshot, 120
    )


async def test_member_segment_cache_dao_delegates_through_base_cache_dao_public_methods():
    """验证 MemberSegmentCacheDAO 通过基类公开方法操作 generation 与条件发布。"""
    snapshot = _make_snapshot("member:segment:users:gen", 2)
    handler = SimpleNamespace(
        capture_generation=AsyncMock(return_value=snapshot),
        publish_loaded_value=AsyncMock(return_value=True),
    )
    dao = MemberSegmentCacheDAO()
    dao._cache_handler = handler

    captured = await dao.capture_generation()
    assert captured == snapshot
    handler.capture_generation.assert_awaited_once_with(
        MemberCacheKeyConstants.MEMBER_SEGMENT_USERS
    )

    ok = await dao.publish_user_ids(101, [10, 20], snapshot)
    assert ok is True
    handler.publish_loaded_value.assert_awaited_once_with(
        MemberCacheKeyConstants.MEMBER_SEGMENT_USERS, "101", [10, 20], snapshot, None
    )
