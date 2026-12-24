from __future__ import annotations

from inspect import unwrap
from types import SimpleNamespace
from unittest.mock import AsyncMock, Mock

import pytest

from framework.common.enums import StatusEnum
from module_system.controller.admin.dept.vo.dept.dept_save_req_vo import DeptSaveReqVO
from module_system.dal.dataobject.dept.dept_do import DeptDO
from module_system.dal.dataobject.dept.post_do import PostDO
from module_system.dal.dataobject.user.admin_user_do import AdminUserDO
from module_system.framework.logger.expression.admin_user_parse_function import (
    AdminUserParseFunction,
)
from module_system.framework.logger.expression.dept_parse_function import DeptParseFunction
from module_system.framework.logger.expression.post_parse_function import PostParseFunction
from module_system.service.dept.dept_service_impl import DeptServiceImpl

pytestmark = pytest.mark.unit


def _make_dept_service(*, existing: DeptDO | None = None, parent: DeptDO | None = None):
    service = DeptServiceImpl()
    service.revisions = SimpleNamespace(advance=AsyncMock())
    service.database = SimpleNamespace(after_commit=Mock())
    service.cache_handler = SimpleNamespace(delete_all=AsyncMock())

    async def _select_by_id(dept_id: int):
        if existing is not None and dept_id == existing.id:
            return existing
        if parent is not None and dept_id == parent.id:
            return parent
        return None

    async def _insert(dept: DeptDO):
        dept.id = 9001
        return dept

    service.dept_mapper = SimpleNamespace(
        select_by_id=AsyncMock(side_effect=_select_by_id),
        select_by_parent_id_and_name=AsyncMock(return_value=None),
        insert=AsyncMock(side_effect=_insert),
        update_by_id=AsyncMock(),
    )
    return service


async def test_create_dept_uses_integer_root_constant_without_mutating_request_vo():
    """新增根部门时使用模型整数常量 DeptDO.PARENT_ID_ROOT，不向请求对象回写字符串。"""
    service = _make_dept_service()
    request = DeptSaveReqVO(name="总部", sort=1, status=StatusEnum.ENABLE.code)
    assert request.parent_id is None

    dept_id = await unwrap(DeptServiceImpl.create_dept)(service, request)

    assert dept_id == 9001
    assert request.parent_id is None
    inserted = service.dept_mapper.insert.await_args.args[0]
    assert inserted.parent_id == DeptDO.PARENT_ID_ROOT
    assert type(inserted.parent_id) is int


async def test_update_dept_omitting_parent_id_preserves_existing_hierarchy():
    """修改部门未提交 parent_id 时必须保持现有上级关系，不得默默移至根节点。"""
    parent = DeptDO(id=100, name="技术中心", parent_id=DeptDO.PARENT_ID_ROOT)
    existing = DeptDO(id=200, name="后端组", parent_id=100)
    service = _make_dept_service(existing=existing, parent=parent)
    request = DeptSaveReqVO(id="200", name="平台研发组", sort=2, status=StatusEnum.ENABLE.code)
    assert "parent_id" not in request.model_fields_set

    await unwrap(DeptServiceImpl.update_dept)(service, request)

    service.dept_mapper.select_by_parent_id_and_name.assert_awaited_once_with(100, "平台研发组")
    written = service.dept_mapper.update_by_id.await_args.args[0]
    assert "parent_id" not in vars(written)


@pytest.mark.parametrize("parent_input", [None, "0"])
async def test_update_dept_explicit_root_parent_moves_to_integer_root_constant(parent_input):
    """修改部门显式提交空值或 '0' 时，才以整数常量移至根节点。"""
    existing = DeptDO(id=200, name="后端组", parent_id=100)
    service = _make_dept_service(existing=existing)
    request = DeptSaveReqVO(
        id="200",
        name="一级部门",
        parent_id=parent_input,
        sort=1,
        status=StatusEnum.ENABLE.code,
    )
    assert "parent_id" in request.model_fields_set

    await unwrap(DeptServiceImpl.update_dept)(service, request)

    service.dept_mapper.select_by_parent_id_and_name.assert_awaited_once_with(
        DeptDO.PARENT_ID_ROOT, "一级部门"
    )
    written = service.dept_mapper.update_by_id.await_args.args[0]
    assert written.parent_id == DeptDO.PARENT_ID_ROOT
    assert type(written.parent_id) is int


async def test_logger_parse_functions_preserve_unresolved_ids_instead_of_blank_strings():
    """审计表达式解析函数在目标不存在时保留业务编号与未解析标记，不得丢失为空串。"""
    user_fn = AdminUserParseFunction()
    user_fn.delegate = SimpleNamespace(
        get_user=AsyncMock(
            side_effect=[
                AdminUserDO(id=1, username="alice", nickname="爱丽丝"),
                AdminUserDO(id=2, username="bob", nickname=None),
                None,
            ]
        )
    )
    assert await user_fn.apply(None) == ""
    assert await user_fn.apply("1") == "爱丽丝"
    assert await user_fn.apply("2") == "bob"
    assert await user_fn.apply("999") == "未知用户(999)"

    dept_fn = DeptParseFunction()
    dept_fn.delegate = SimpleNamespace(
        get_dept=AsyncMock(side_effect=[DeptDO(id=10, name="研发部"), None])
    )
    assert await dept_fn.apply(None) == ""
    assert await dept_fn.apply("10") == "研发部"
    assert await dept_fn.apply("888") == "未知部门(888)"

    post_fn = PostParseFunction()
    post_fn.delegate = SimpleNamespace(
        get_post=AsyncMock(side_effect=[PostDO(id=20, name="架构师"), None])
    )
    assert await post_fn.apply(None) == ""
    assert await post_fn.apply("20") == "架构师"
    assert await post_fn.apply("777") == "未知岗位(777)"
