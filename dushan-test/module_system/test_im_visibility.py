from types import SimpleNamespace
from unittest.mock import AsyncMock, Mock

import pytest

from framework.starter_data_permission.public import DataPermissionException
from framework.starter_security.public import SecurityException, SecurityRealm
from module_system.service.permission.permission_service_impl import PermissionServiceImpl


def visibility(scopes, current=10, peer=20, *, owner=False):
    service = PermissionServiceImpl()
    session = SimpleNamespace(account_id="1", realm=SecurityRealm.ACCOUNT, domain="admin")
    service.security = SimpleNamespace(require=lambda: session)
    service._check_revision = AsyncMock()
    service.users = SimpleNamespace(
        read_from_primary=AsyncMock(
            return_value=SimpleNamespace(all=lambda: [(1, current), (2, peer)])
        )
    )
    service.access_policy = SimpleNamespace(is_owner=Mock(return_value=owner))
    service._roles = AsyncMock(
        return_value=[
            SimpleNamespace(data_scope=scope, data_scope_dept_ids=[10]) for scope in scopes
        ]
    )
    service.department_descendants = AsyncMock(return_value=frozenset({"10"}))

    async def members(identity, departments):
        assert identity is session
        return frozenset({"1"}) if str(current) in departments else frozenset()

    service.department_memberships = members
    return service


@pytest.mark.parametrize(
    "scopes,department,expected",
    [
        ([1], 20, True),
        ([2], 20, True),
        ([3], 20, False),
        ([3], 10, True),
        ([4], 20, True),
        ([5], 10, False),
        ([], 10, False),
        ([5, 2], 20, True),
        ([5, 3], 20, False),
    ],
)
async def test_reverse_scope_uses_peers_roles_and_department(scopes, department, expected):
    service = visibility(scopes, peer=department)
    assert await service.can_view_current_user(2) is expected
    service._roles.assert_awaited_once_with(2)
    if 4 in scopes:
        service.department_descendants.assert_awaited_once_with(
            service.security.require(), str(department)
        )
    with pytest.raises(SecurityException):
        await service.get_dept_data_permission(2)


async def test_invisible_wrong_domain_or_missing_department_never_grants_access():
    service = visibility([3], None, None)
    with pytest.raises(DataPermissionException):
        await service.can_view_current_user(2)
    assert not await service.can_view_current_user(1)
    service.users.read_from_primary.return_value = SimpleNamespace(all=lambda: [(1, 10)])
    assert not await service.can_view_current_user(2)
    service.security.require().domain = "member"
    with pytest.raises(SecurityException):
        await service.can_view_current_user(2)
    service = visibility([], owner=True)
    assert await service.can_view_current_user(2)
    service._roles.assert_not_awaited()
