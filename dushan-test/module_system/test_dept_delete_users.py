"""P1-02 / N1-01 回归：部门下仍有归属用户时，单删和批量删除均拒绝并保留部门。"""

from inspect import unwrap
from types import SimpleNamespace
from typing import get_type_hints
from unittest.mock import AsyncMock, Mock

import pytest

from framework.common.exception import ServiceException
from framework.starter_di.public import Inject
from module_system.dal.dataobject.dept.dept_do import DeptDO
from module_system.dal.dataobject.user.admin_user_do import AdminUserDO
from module_system.dal.mapper.user.admin_user_mapper import AdminUserMapper
from module_system.definitions.constants.error_code_constants import ErrorCodeConstants
from module_system.service.dept.dept_service_impl import DeptServiceImpl

pytestmark = pytest.mark.unit


def _make_dept_service(
    *,
    dept: DeptDO | None = None,
    child_count: int = 0,
    user_count: int = 0,
    batch_child_count: int = 0,
    batch_user_count: int = 0,
    batch_deleted: int = 0,
) -> DeptServiceImpl:
    service = DeptServiceImpl()
    service.revisions = SimpleNamespace(advance=AsyncMock())
    service.database = SimpleNamespace(after_commit=Mock())
    service.cache_handler = SimpleNamespace(delete_all=AsyncMock())
    service.dept_mapper = SimpleNamespace(
        select_by_id=AsyncMock(return_value=dept),
        select_count_by_parent_id=AsyncMock(return_value=child_count),
        count=AsyncMock(return_value=batch_child_count),
        delete_by_id=AsyncMock(),
        delete_by_ids=AsyncMock(return_value=batch_deleted),
    )
    service.user_mapper = SimpleNamespace(
        select_count_by_dept_id=AsyncMock(return_value=user_count),
        count=AsyncMock(return_value=batch_user_count),
    )
    return service


def test_dept_service_declares_user_mapper_injection():
    assert isinstance(DeptServiceImpl.user_mapper, Inject)
    assert get_type_hints(DeptServiceImpl)["user_mapper"] is AdminUserMapper


async def test_delete_dept_rejects_when_users_exist():
    service = _make_dept_service(dept=DeptDO(id=101, name="研发部"), user_count=1)

    with pytest.raises(ServiceException) as error:
        await unwrap(DeptServiceImpl.delete_dept)(service, 101)

    assert error.value.error_code == ErrorCodeConstants.DEPT_EXISTS_USER
    assert error.value.msg == ErrorCodeConstants.DEPT_EXISTS_USER.description
    service.user_mapper.select_count_by_dept_id.assert_awaited_once_with(101)
    service.dept_mapper.delete_by_id.assert_not_awaited()


async def test_delete_dept_keeps_children_check_before_user_check():
    service = _make_dept_service(dept=DeptDO(id=101, name="研发部"), child_count=1, user_count=1)

    with pytest.raises(ServiceException) as error:
        await unwrap(DeptServiceImpl.delete_dept)(service, 101)

    assert error.value.error_code == ErrorCodeConstants.DEPT_EXITS_CHILDREN
    service.user_mapper.select_count_by_dept_id.assert_not_awaited()
    service.dept_mapper.delete_by_id.assert_not_awaited()


async def test_delete_dept_allows_when_no_children_and_no_users():
    service = _make_dept_service(dept=DeptDO(id=102, name="空部门"), child_count=0, user_count=0)

    await unwrap(DeptServiceImpl.delete_dept)(service, 102)

    service.user_mapper.select_count_by_dept_id.assert_awaited_once_with(102)
    service.dept_mapper.delete_by_id.assert_awaited_once_with(102)


async def test_delete_dept_batch_rejects_when_any_dept_has_users():
    service = _make_dept_service(batch_child_count=0, batch_user_count=2)

    with pytest.raises(ServiceException) as error:
        await unwrap(DeptServiceImpl.delete_dept_batch)(service, [101, 102])

    assert error.value.error_code == ErrorCodeConstants.DEPT_EXISTS_USER
    assert error.value.msg == ErrorCodeConstants.DEPT_EXISTS_USER.description
    service.user_mapper.count.assert_awaited_once()
    (condition,) = service.user_mapper.count.await_args.args
    assert condition.compare(AdminUserDO.dept_id.in_([101, 102]))
    service.dept_mapper.delete_by_ids.assert_not_awaited()


async def test_delete_dept_batch_allows_when_no_children_and_no_users():
    service = _make_dept_service(batch_child_count=0, batch_user_count=0, batch_deleted=2)

    deleted = await unwrap(DeptServiceImpl.delete_dept_batch)(service, [101, 102])

    assert deleted == 2
    service.user_mapper.count.assert_awaited_once()
    (condition,) = service.user_mapper.count.await_args.args
    assert condition.compare(AdminUserDO.dept_id.in_([101, 102]))
    service.dept_mapper.delete_by_ids.assert_awaited_once_with([101, 102])
