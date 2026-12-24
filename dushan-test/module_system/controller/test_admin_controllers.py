import importlib
import pkgutil
from types import SimpleNamespace
from unittest.mock import AsyncMock

import pytest
from fastapi import APIRouter
from fastapi.routing import APIRoute, _iter_routes_with_context

from framework.common.exception import ServiceException
from framework.common.schemas.request import IdReqVO
from framework.starter_web.routing.route_policy import RoutePolicy
from module_system.controller.admin.dept.post_controller import PostController
from module_system.controller.admin.dict.dict_type_controller import DictTypeController
from module_system.controller.admin.mail.mail_account_controller import MailAccountController
from module_system.controller.admin.mail.mail_template_controller import MailTemplateController
from module_system.controller.admin.oauth2.oauth2_client_controller import Oauth2ClientController
from module_system.definitions.constants.error_code_constants import ErrorCodeConstants
from module_system.router import admin_router_main

pytestmark = pytest.mark.unit


def _discover() -> set:
    package = importlib.import_module("module_system.controller.admin")
    found = set()
    for info in pkgutil.walk_packages(package.__path__, f"{package.__name__}."):
        if not info.name.endswith("_controller"):
            continue
        module = importlib.import_module(info.name)
        for value in vars(module).values():
            if isinstance(value, APIRouter):
                found.update(
                    route.endpoint for route in value.routes if isinstance(route, APIRoute)
                )
    return found


def test_listed_controllers_match_actual_code():
    actual = {
        route.endpoint
        for route, _ in _iter_routes_with_context(admin_router_main.routes)
        if isinstance(route, APIRoute)
    }
    assert actual == _discover()


def test_every_controller_uses_shared_prefix():
    assert admin_router_main.routes
    assert all(
        (context.path if context else route.path).startswith("/admin-api/system/")
        for route, context in _iter_routes_with_context(admin_router_main.routes)
    )


def test_controller_entries_have_explicit_access_policy():
    for endpoint in _discover():
        assert isinstance(getattr(endpoint, RoutePolicy.ATTRIBUTE, None), RoutePolicy), endpoint


@pytest.mark.parametrize("module_name", ["module_system", "module_infra"])
def test_routes_follow_business_domains_without_duplicate_entries(module_name):
    mounted = set()
    for router in importlib.import_module(f"{module_name}.router").routers:
        for route, context in _iter_routes_with_context(router.routes):
            if not isinstance(route, APIRoute):
                continue
            path = context.path if context else route.path
            domain = route.endpoint.__module__.split(".controller.", 1)[1].split(".")[1]
            assert path.split("/")[3] == domain.replace("_", "-"), (path, domain)
            for method in route.methods:
                entry = (method, path)
                assert entry not in mounted, entry
                mounted.add(entry)


async def test_get_missing_post_raises_post_not_found():
    service = SimpleNamespace(get_post=AsyncMock(return_value=None))

    with pytest.raises(ServiceException) as error:
        await PostController.get_post(IdReqVO(id="10"), service)

    assert error.value.error_code == ErrorCodeConstants.POST_NOT_FOUND


async def test_get_missing_dict_type_raises_dict_type_not_exists():
    service = SimpleNamespace(get_dict_type_by_id=AsyncMock(return_value=None))

    with pytest.raises(ServiceException) as error:
        await DictTypeController.get_dict_type(IdReqVO(id="10"), service)

    assert error.value.error_code == ErrorCodeConstants.DICT_TYPE_NOT_EXISTS


async def test_get_missing_mail_account_raises_mail_account_not_exists():
    service = SimpleNamespace(get_mail_account=AsyncMock(return_value=None))

    with pytest.raises(ServiceException) as error:
        await MailAccountController.get_mail_account(IdReqVO(id="10"), service)

    assert error.value.error_code == ErrorCodeConstants.MAIL_ACCOUNT_NOT_EXISTS


async def test_get_missing_mail_template_raises_mail_template_not_exists():
    service = SimpleNamespace(get_mail_template=AsyncMock(return_value=None))

    with pytest.raises(ServiceException) as error:
        await MailTemplateController.get_mail_template(IdReqVO(id="10"), service)

    assert error.value.error_code == ErrorCodeConstants.MAIL_TEMPLATE_NOT_EXISTS


async def test_get_missing_oauth2_client_raises_oauth2_client_not_exists():
    service = SimpleNamespace(get_oauth2_client=AsyncMock(return_value=None))

    with pytest.raises(ServiceException) as error:
        await Oauth2ClientController.get_oauth2_client(IdReqVO(id="10"), service)

    assert error.value.error_code == ErrorCodeConstants.OAUTH2_CLIENT_NOT_EXISTS
