from types import SimpleNamespace
from unittest.mock import patch

import pytest
from fastapi import FastAPI

from fixtures.config_factory import ConfigFactory
from framework.common.enums import ApplicationEnvironmentEnum
from framework.starter_di.public import ApplicationContext
from framework.starter_i18n.config.i18n_options import I18nOptions
from framework.starter_i18n.starter.i18n_starter import I18nStarter
from framework.starter_module.config.module_settings import ModuleSettings
from framework.starter_module.core.module_loader import ModuleLoader
from framework.starter_security.integration.security_access import SecurityAccess
from framework.starter_web.routing.route_registrar import RouteRegistrar
from module_ai.framework.tool.catalog_resource import CatalogResource
from module_ai.framework.tool.route_catalog import RouteCatalog
from module_pay.config.pay_settings import PaySettings
from server.routing.module_router_loader import ModuleRouterLoader


def publish(mock: bool, packages) -> RouteCatalog:
    modules = ModuleLoader.load(
        ModuleSettings(packages=packages, enabled=[p.removeprefix("module_") for p in packages])
    )
    app = FastAPI()
    registrar = RouteRegistrar(app, SecurityAccess())
    registrar.public_context_parameters = lambda _: []
    settings = {
        PaySettings: SimpleNamespace(mode="test", mock_enabled=mock),
        ApplicationEnvironmentEnum: SimpleNamespace(value="test"),
    }
    with patch.object(ApplicationContext, "lookup", side_effect=settings.__getitem__):
        for request in ModuleRouterLoader.registrations(modules):
            registrar.include(request)
    registrar.seal()
    options = ConfigFactory.build(
        I18nOptions,
        "i18n",
        resource_roots=[
            dict(path=module.root / root.path, scope=root.scope, required=root.required)
            for module in modules
            for root in module.definition.resource_roots
        ],
    )
    translator = I18nStarter.initialize(options, base_dir=modules[0].root.parent)
    return RouteCatalog(app.router.routes, CatalogResource().load(), translator.catalog)


@pytest.fixture(scope="session")
def catalog():
    return publish(True, ConfigFactory.values()["modules"]["packages"])


@pytest.fixture(scope="session")
def ordinary():
    return publish(False, ConfigFactory.values()["modules"]["packages"])


@pytest.fixture(scope="session")
def core_catalog():
    return publish(False, ["framework", "module_system", "module_infra", "module_ai"])
