from inspect import unwrap
from types import SimpleNamespace
from unittest.mock import AsyncMock, Mock

import pytest
from pydantic import ValidationError

from module_system.controller.admin.permission.vo.menu.menu_save_vo import MenuSaveVO
from module_system.dal.dataobject.permission.menu_do import MenuDO
from module_system.service.permission.menu_service_impl import MenuServiceImpl

pytestmark = pytest.mark.unit


def _menu_payload(kind: str, **overrides):
    base = {
        "name": "外链测试",
        "kind": kind,
        "sort": 1,
        "parentId": "0",
        "path": "/docs",
        "status": 1,
    }
    if kind in ("link", "iframe"):
        base["url"] = "https://example.com/docs"
    base.update(overrides)
    return base


@pytest.mark.parametrize("kind", ["group", "page", "link", "iframe"])
@pytest.mark.parametrize(
    "path",
    ["__OMIT__", None, "", "   ", "/docs?a=1", "/docs#hash", r"/docs\bad", "//evil.com"],
)
def test_menu_save_rejects_empty_or_invalid_path_for_routed_kinds(kind, path):
    payload = _menu_payload(kind)
    if path == "__OMIT__":
        payload.pop("path")
    else:
        payload["path"] = path

    with pytest.raises(ValidationError) as caught:
        MenuSaveVO.model_validate(payload)

    assert any(error["loc"] == ("path",) for error in caught.value.errors())


@pytest.mark.parametrize("kind", ["link", "iframe"])
@pytest.mark.parametrize(
    "url",
    [
        "__OMIT__",
        None,
        "",
        "   ",
        "javascript:alert(1)",
        "ftp://example.com/file",
        "https://user:pass@example.com/docs",
        "not-a-url",
    ],
)
def test_menu_save_rejects_missing_or_non_http_url_for_external_kinds(kind, url):
    payload = _menu_payload(kind)
    if url == "__OMIT__":
        payload.pop("url")
    else:
        payload["url"] = url

    with pytest.raises(ValidationError) as caught:
        MenuSaveVO.model_validate(payload)

    assert any(error["loc"] == ("url",) for error in caught.value.errors())


@pytest.mark.parametrize("kind", ["link", "iframe"])
def test_menu_save_accepts_valid_external_menu_and_action_allows_empty_path(kind):
    external = MenuSaveVO.model_validate(
        _menu_payload(kind, path="/ext", url="https://example.com")
    )
    assert external.kind == kind
    assert external.path == "/ext"
    assert external.url == "https://example.com"

    action = MenuSaveVO.model_validate(
        {
            "name": "新增按钮",
            "kind": "action",
            "sort": 1,
            "parentId": "10",
            "permission": "system:demo:create",
            "status": 1,
        }
    )
    assert action.kind == "action"
    assert action.path is None


@pytest.mark.asyncio
@pytest.mark.parametrize("kind", ["link", "iframe"])
async def test_create_external_menu_persists_path_and_url(kind):
    request = MenuSaveVO.model_validate(
        _menu_payload(kind, path="/external-docs", url="https://example.com/guide")
    )
    service = MenuServiceImpl()
    service.revisions = SimpleNamespace(advance=AsyncMock())
    service.database = SimpleNamespace(after_commit=Mock())
    service.cache_handler = SimpleNamespace(delete_all=AsyncMock())
    service.validate_parent_menu = AsyncMock()
    service.validate_menu = AsyncMock()

    async def fake_insert(menu: MenuDO):
        menu.id = 1001
        return menu

    service.menu_mapper = SimpleNamespace(insert=AsyncMock(side_effect=fake_insert))

    created_id = await unwrap(MenuServiceImpl.create_menu)(service, request)

    assert created_id == 1001
    written = service.menu_mapper.insert.call_args.args[0]
    assert written.kind == kind
    assert written.path == "/external-docs"
    assert written.url == "https://example.com/guide"
