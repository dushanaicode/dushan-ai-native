from collections.abc import Sequence

from fastapi import APIRouter

from framework.common.exception.exceptions.configuration_exception import ConfigurationException
from framework.common.importing.package_locator import PackageLocator
from framework.starter_module.core.resolved_module import ResolvedModule
from framework.starter_web.routing.router_registration import RouterRegistration


class ModuleRouterLoader:
    """按启用顺序校验来源并导入各模块 module.toml 声明的路由；未启用模块不导入、不登记。"""

    @staticmethod
    def registrations(modules: Sequence[ResolvedModule]) -> tuple[RouterRegistration, ...]:
        requests = []
        for module in modules:
            module_root = module.root.resolve()
            for target in module.definition.routers:
                name, separator, attribute = target.partition(":")
                if (
                    not separator
                    or not (name == "." or PackageLocator.is_valid_name(name))
                    or not PackageLocator.is_valid_name(attribute)
                    or "." in attribute
                ):
                    raise ConfigurationException(
                        msg=f"模块路由声明格式无效: {module.definition.name} ({target})"
                    )
                package = module.definition.package
                module_name = package if name == "." else f"{package}.{name}"
                source = PackageLocator.locate(module_name)
                if not source.is_relative_to(module_root):
                    raise ConfigurationException(
                        msg=f"模块路由越出模块目录: {module.definition.name} ({target})"
                    )
                requests.append((module.definition.name, target, module_name, attribute, source))

        loaded = {}
        result = []
        for owner, target, module_name, attribute, source in requests:
            if module_name not in loaded:
                loaded[module_name] = PackageLocator.import_source(module_name, source)
            imported = loaded[module_name]
            module_vars = vars(imported)
            if attribute not in module_vars:
                raise ConfigurationException(
                    msg=f"模块路由声明必须指向 APIRouter 列表: {owner} ({target})"
                )
            routers = module_vars[attribute]
            if not isinstance(routers, (list, tuple)) or not all(
                isinstance(router, APIRouter) for router in routers
            ):
                raise ConfigurationException(
                    msg=f"模块路由声明必须指向 APIRouter 列表: {owner} ({target})"
                )
            result.extend(RouterRegistration(router) for router in routers)
        return tuple(result)
