"""N5-02 回归：_revoke_family 须先更新刷新令牌、再更新访问令牌，避免与刷新路径加锁顺序相反引发死锁。"""

from inspect import unwrap
from types import SimpleNamespace
from unittest.mock import AsyncMock

import pytest

from module_system.dal.dataobject.oauth2.oauth2_access_token_do import OAuth2AccessTokenDO
from module_system.service.oauth2.oauth2_token_service_impl import OAuth2TokenServiceImpl

pytestmark = pytest.mark.unit


async def test_revoke_family_updates_refresh_tokens_before_access_tokens():
    events: list[tuple] = []
    callbacks: list[object] = []
    rows = [
        OAuth2AccessTokenDO(id=1, token_digest="digest-1", family_id="family-lock-order"),
        OAuth2AccessTokenDO(id=2, token_digest="digest-2", family_id="family-lock-order"),
    ]

    async def revoke_refresh_family(family_id: str) -> int:
        events.append(("refresh_tokens.revoke_family", family_id))
        return 1

    async def select_access_tokens(condition):
        events.append(("access_tokens.select_list", condition))
        return rows

    async def update_access_tokens(values, condition):
        events.append(("access_tokens.update_by_condition", values, condition))
        return len(rows)

    def after_commit(callback, *, required: bool, name: str):
        events.append(("database.after_commit", name, required))
        callbacks.append(callback)

    service = OAuth2TokenServiceImpl()
    service.refresh_tokens = SimpleNamespace(
        revoke_family=AsyncMock(side_effect=revoke_refresh_family)
    )
    service.access_tokens = SimpleNamespace(
        select_list=AsyncMock(side_effect=select_access_tokens),
        update_by_condition=AsyncMock(side_effect=update_access_tokens),
    )
    service.cache = SimpleNamespace(
        delete_many=AsyncMock(),
    )
    service.database = SimpleNamespace(after_commit=after_commit)
    service._notify_revocation = AsyncMock()

    await unwrap(OAuth2TokenServiceImpl._revoke_family)(service, "family-lock-order")

    step_names = [item[0] for item in events]
    assert step_names.index("refresh_tokens.revoke_family") < step_names.index(
        "access_tokens.update_by_condition"
    )
    assert step_names == [
        "refresh_tokens.revoke_family",
        "access_tokens.select_list",
        "access_tokens.update_by_condition",
        "database.after_commit",
        "database.after_commit",
    ]
    assert events[0] == ("refresh_tokens.revoke_family", "family-lock-order")
    assert events[1][1].compare(OAuth2AccessTokenDO.family_id == "family-lock-order")
    assert events[2][1] == {"revoked": True}
    assert events[2][2].compare(OAuth2AccessTokenDO.family_id == "family-lock-order")
    assert events[3] == ("database.after_commit", "oauth2-revoke", True)
    assert events[4] == ("database.after_commit", "oauth2-revoke-ws", True)
    assert len(callbacks) == 2
    service._notify_revocation.assert_not_awaited()
    await callbacks[0]()
    await callbacks[1]()
    service._notify_revocation.assert_awaited_once_with("family-lock-order")
    service.cache.delete_many.assert_awaited_once_with(["digest-1", "digest-2"])
