"""在线用户列表登录名称回归测试。"""

from __future__ import annotations

from datetime import datetime, timezone
from types import SimpleNamespace
from unittest.mock import AsyncMock

import pytest

from module_infra.controller.admin.online.vo.online_info_req_vo import OnlineInfoReqVO
from module_infra.service.online.online_service_impl import OnlineServiceImpl

pytestmark = pytest.mark.unit


def _make_service():
    rows = [
        SimpleNamespace(
            family_id="fam-1",
            username="e2ep5on62031",
            nickname="E2E-P5-在线用户62031",
            dept_name="研发部",
            ipaddr="127.0.0.1",
            login_location="内网IP",
            browser="Chrome",
            os="Windows",
            login_time=datetime(2026, 12, 8, 12, 0, tzinfo=timezone.utc),
        ),
        SimpleNamespace(
            family_id="fam-2",
            username="admin",
            nickname="管理员",
            dept_name="研发部",
            ipaddr="10.0.0.2",
            login_location="内网IP",
            browser="Chrome",
            os="Windows",
            login_time=datetime(2026, 12, 8, 12, 5, tzinfo=timezone.utc),
        ),
    ]
    service = OnlineServiceImpl()
    service.sessions = SimpleNamespace(
        list_sessions=AsyncMock(return_value=rows),
        revoke_session=AsyncMock(),
    )
    return service


async def test_online_list_returns_login_username_not_nickname():
    """在线用户列表返回的 user_name 应为登录账号 username，而非昵称 nickname。"""
    service = _make_service()

    items = await service.get_online_list(OnlineInfoReqVO())

    assert [(item.token_id, item.user_name) for item in items] == [
        ("fam-1", "e2ep5on62031"),
        ("fam-2", "admin"),
    ]


async def test_online_list_query_keeps_matching_username_and_nickname():
    """按用户名或昵称筛选的匹配逻辑保持不变，但结果 user_name 始终返回登录账号。"""
    service = _make_service()

    by_username = await service.get_online_list(OnlineInfoReqVO(user_name="e2ep5on62031"))
    by_nickname = await service.get_online_list(OnlineInfoReqVO(user_name="E2E-P5-在线用户62031"))

    assert [item.user_name for item in by_username] == ["e2ep5on62031"]
    assert [item.user_name for item in by_nickname] == ["e2ep5on62031"]
