from contextlib import asynccontextmanager
from types import SimpleNamespace
from unittest.mock import AsyncMock, Mock, call

import pytest
from sqlalchemy.dialects import mysql

from framework.common.exception import GlobalErrorCodeConstants, ServiceException
from framework.starter_database.ddl.ddl_cli import DdlCli
from framework.starter_di.context.application_context import ApplicationContext
from framework.starter_security.public import SecurityErrorCodes, SecurityException
from module_system.dal.dataobject.permission.role_menu_do import RoleMenuDO
from module_system.dal.mapper.permission.role_menu_mapper import RoleMenuMapper
from module_system.definitions.constants.error_code_constants import ErrorCodeConstants
from module_system.definitions.enums.permission.role_code_enum import RoleCodeEnum
from module_system.service.permission.permission_service_impl import PermissionServiceImpl

DdlCli._import_models("module_system")
DdlCli._import_models("module_infra")

pytestmark = pytest.mark.unit


@pytest.mark.parametrize(
    ("current", "wanted"),
    [(set(), set()), ({1, 2}, {1, 2}), (set(), {1, 2}), ({1, 2}, set()), ({1, 2}, {2, 3, 4})],
)
async def test_mapper_sync_preserves_intersection_and_writes_only_differences(current, wanted):
    """保留共有关系，只软删撤销项并批量添加新项。"""
    mapper = RoleMenuMapper()
    mapper.soft_delete_by_condition = AsyncMock()
    mapper.insert_batch = AsyncMock()

    assert await mapper.sync_menu_ids(17, current, wanted) is (current != wanted)

    mapper.insert_batch.assert_awaited_once()
    (inserted,) = mapper.insert_batch.await_args.args
    assert all(isinstance(row, RoleMenuDO) for row in inserted)
    assert {(row.role_id, row.menu_id) for row in inserted} == {
        (17, menu_id) for menu_id in wanted - current
    }
    if current - wanted:
        mapper.soft_delete_by_condition.assert_awaited_once()
        role_condition, menu_condition = mapper.soft_delete_by_condition.await_args.args
        assert role_condition.left.name == "role_id"
        assert list(role_condition.compile(dialect=mysql.dialect()).params.values()) == [17]
        assert menu_condition.left.name == "menu_id"
        assert set(menu_condition.right.value) == current - wanted
    else:
        mapper.soft_delete_by_condition.assert_not_awaited()


@pytest.fixture
def permission_sync(monkeypatch):
    """执行真实事务装饰器、Service 和差量 Mapper，仅替换持久化与身份资源。"""
    events = []

    @asynccontextmanager
    async def transaction(**kwargs):
        """记录事务边界，验证失败不会被服务吞掉。"""
        events.append("begin")
        try:
            yield
        except BaseException:
            events.append("rollback")
            raise
        else:
            events.append("commit")

    database = SimpleNamespace(transaction=transaction)
    monkeypatch.setattr(ApplicationContext, "lookup", Mock(return_value=database))
    service = PermissionServiceImpl()
    service.roles = SimpleNamespace(
        select_by_id_for_update=AsyncMock(return_value=SimpleNamespace(id=17, code="operator"))
    )
    service.menus = SimpleNamespace(select_by_ids=AsyncMock(return_value=[object(), object()]))
    service.access_policy = SimpleNamespace(
        is_delegatable_menu=Mock(return_value=True), require_owner=Mock()
    )
    mapper = RoleMenuMapper()
    mapper.select_list_by_role_id = AsyncMock(
        return_value=[SimpleNamespace(menu_id=1), SimpleNamespace(menu_id=2)]
    )
    mapper.soft_delete_by_condition = AsyncMock(side_effect=lambda *args: events.append("delete"))
    mapper.insert_batch = AsyncMock(side_effect=lambda *args: events.append("insert"))
    service.role_menu_mapper = mapper
    service.revisions = SimpleNamespace(
        lock_current=AsyncMock(side_effect=lambda: (events.append("lock"), 5)[1]),
        advance=AsyncMock(side_effect=lambda: events.append("version")),
    )
    service.events = SimpleNamespace(
        invalidate_all=AsyncMock(side_effect=lambda: events.append("cache"))
    )
    return service, events


@pytest.mark.parametrize("wanted", [{2, 3}, {1, 2}])
async def test_permission_sync_keeps_transaction_revision_and_cache_even_when_unchanged(
    permission_sync, wanted
):
    """关系变化和重复提交均在锁内比对基线版本，并保留版本推进与缓存失效语义。"""
    service, events = permission_sync
    await service.assign_role_menu(17, wanted, 5)
    service.access_policy.require_owner.assert_called_once_with()
    service.revisions.lock_current.assert_awaited_once_with()
    service.roles.select_by_id_for_update.assert_awaited_once_with(17)
    service.menus.select_by_ids.assert_awaited_once_with(wanted)
    assert service.access_policy.is_delegatable_menu.call_args_list == [
        call(menu) for menu in service.menus.select_by_ids.return_value
    ]
    service.role_menu_mapper.select_list_by_role_id.assert_awaited_once_with(17)
    service.revisions.advance.assert_awaited_once()
    service.events.invalidate_all.assert_awaited_once()
    assert events == (
        ["begin", "lock", "delete", "insert", "version", "cache", "commit"]
        if wanted == {2, 3}
        else ["begin", "lock", "insert", "version", "cache", "commit"]
    )


@pytest.mark.parametrize("failure", ["stale", "role", "owner", "menu", "restricted"])
async def test_permission_rejects_invalid_grants_before_relationship_writes(
    permission_sync, failure
):
    """所有者身份、基线版本冲突、角色存在性、菜单存在性和可分配范围均先于落库。"""
    service, events = permission_sync
    expected = ServiceException
    revision = 5
    if failure == "stale":
        revision = 4
        code = GlobalErrorCodeConstants.CONFLICT.code
    elif failure == "role":
        service.roles.select_by_id_for_update.return_value = None
        code = ErrorCodeConstants.ROLE_NOT_EXISTS.code
    elif failure == "owner":
        service.roles.select_by_id_for_update.return_value.code = RoleCodeEnum.SUPER_ADMIN.code
        service.access_policy.require_owner.side_effect = SecurityException(
            SecurityErrorCodes.DENIED
        )
        expected = SecurityException
        code = SecurityErrorCodes.DENIED.code
    elif failure == "menu":
        service.menus.select_by_ids.return_value = [object()]
        code = ErrorCodeConstants.MENU_NOT_EXISTS.code
    else:
        service.access_policy.is_delegatable_menu.side_effect = [True, False]
        expected = SecurityException
        code = SecurityErrorCodes.DENIED.code

    with pytest.raises(expected) as caught:
        await service.assign_role_menu(17, {2, 3}, revision)

    assert caught.value.error_code.code == code
    if failure == "stale":
        service.roles.select_by_id_for_update.assert_not_awaited()
    service.role_menu_mapper.select_list_by_role_id.assert_not_awaited()
    service.role_menu_mapper.soft_delete_by_condition.assert_not_awaited()
    service.role_menu_mapper.insert_batch.assert_not_awaited()
    service.revisions.advance.assert_not_awaited()
    service.events.invalidate_all.assert_not_awaited()
    assert events == (
        ["begin", "rollback"] if failure == "owner" else ["begin", "lock", "rollback"]
    )


async def test_permission_sync_write_failure_rolls_back_without_version_or_cache(permission_sync):
    """批量新增失败向外传播，让原事务回滚已经执行的撤销操作。"""
    service, events = permission_sync
    service.role_menu_mapper.insert_batch.side_effect = RuntimeError("insert failed")

    with pytest.raises(RuntimeError, match="insert failed"):
        await service.assign_role_menu(17, {2, 3}, 5)

    assert events == ["begin", "lock", "delete", "rollback"]
    service.revisions.advance.assert_not_awaited()
    service.events.invalidate_all.assert_not_awaited()
