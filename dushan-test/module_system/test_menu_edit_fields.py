from datetime import datetime
from inspect import unwrap
from types import SimpleNamespace
from unittest.mock import AsyncMock, Mock

import pytest

from framework.common.schemas.request import IdReqVO
from module_system.controller.admin.permission.menu_controller import MenuController
from module_system.controller.admin.permission.vo.menu.menu_save_vo import MenuSaveVO
from module_system.dal.dataobject.permission.menu_do import MenuDO
from module_system.service.permission.menu_service_impl import MenuServiceImpl

pytestmark = pytest.mark.unit


@pytest.mark.asyncio
async def test_menu_detail_returns_always_show_and_data_permission():
    row = SimpleNamespace(
        id=42,
        name="数据页面",
        permission="system:demo:query",
        kind="page",
        sort=1,
        parent_id=0,
        path="/demo",
        icon="ep:menu",
        component="system/demo/index",
        component_name="SystemDemo",
        status=1,
        visible=True,
        keep_alive=False,
        always_show=False,
        url=None,
        data_permission=True,
        create_time=datetime(2026, 1, 1, 0, 0, 0),
    )
    service = SimpleNamespace(get_menu=AsyncMock(return_value=row))

    response = await MenuController.get_menu(IdReqVO(id="42"), service)
    data = response.model_dump(by_alias=True)["data"]

    assert data["alwaysShow"] is False
    assert data["dataPermission"] is True


@pytest.mark.asyncio
@pytest.mark.parametrize(
    ("optional", "expected_present"),
    [
        ({}, False),
        ({"alwaysShow": False, "dataPermission": True}, True),
    ],
)
async def test_update_menu_preserves_unset_always_show_and_data_permission(
    optional, expected_present
):
    request = MenuSaveVO.model_validate(
        {
            "id": "42",
            "name": "页面修改",
            "kind": "page",
            "sort": 2,
            "parentId": "0",
            "path": "/demo",
            "status": 1,
            **optional,
        }
    )
    service = MenuServiceImpl()
    service.revisions = SimpleNamespace(advance=AsyncMock())
    service.database = SimpleNamespace(after_commit=Mock())
    service.cache_handler = SimpleNamespace(delete_all=AsyncMock())
    service.validate_parent_menu = AsyncMock()
    service.validate_menu = AsyncMock()
    service.menu_mapper = SimpleNamespace(
        select_by_id=AsyncMock(return_value=MenuDO(id=42, kind="page", always_show=False)),
        update_by_id=AsyncMock(),
    )

    await unwrap(MenuServiceImpl.update_menu)(service, request)

    written = service.menu_mapper.update_by_id.call_args.args[0]
    assert ("always_show" in vars(written)) is expected_present
    assert ("data_permission" in vars(written)) is expected_present
    if expected_present:
        assert written.always_show is False
        assert written.data_permission is True


@pytest.mark.parametrize("clear", [False, True])
async def test_page_to_action_clears_route_fields_and_respects_permission(clear):
    service = MenuServiceImpl()
    service.revisions = SimpleNamespace(advance=AsyncMock())
    service._register_cache_invalidation = Mock()
    service.validate_parent_menu = AsyncMock()
    service.validate_menu = AsyncMock()
    old = MenuDO(
        id=42,
        kind="page",
        path="/demo",
        icon="ep:edit",
        component="system/demo",
        component_name="SystemDemo",
        permission="edit",
    )
    service.menu_mapper = SimpleNamespace(
        select_by_id=AsyncMock(return_value=old), update_by_id=AsyncMock()
    )
    fields = {"permission": None} if clear else {}
    request = MenuSaveVO(
        id="42", name="编辑", kind="action", sort=1, parent_id="0", status=1, **fields
    )
    await unwrap(service.update_menu)(service, request)
    written = vars(service.menu_mapper.update_by_id.await_args.args[0])
    assert written["kind"] == "action"
    for field in ("component", "component_name", "icon", "path"):
        assert written[field] == ""
    assert (vars(old) | written)["permission"] == ("" if clear else "edit")
