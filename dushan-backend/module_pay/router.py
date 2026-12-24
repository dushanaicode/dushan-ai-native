from collections.abc import Iterator

from fastapi import APIRouter

from framework.common.enums import ApplicationEnvironmentEnum
from framework.starter_di.public import ApplicationContext
from module_pay.config.pay_settings import PaySettings
from module_pay.controller.admin.admin_router import admin_router, mock_router
from module_pay.controller.admin.notify.notify_controller import notify_router
from module_pay.controller.app.app_router import app_router


class _PayRouters(tuple[APIRouter, ...]):
    """宿主在当前应用的 Web 启动步骤枚举路由，不能在首次导入时固化模拟开关。"""

    def __iter__(self) -> Iterator[APIRouter]:
        yield from super().__iter__()
        settings = ApplicationContext.lookup(PaySettings)
        if (
            settings.mode in ("dev", "test")
            and settings.mock_enabled
            and ApplicationContext.lookup(ApplicationEnvironmentEnum).value == settings.mode
        ):
            yield mock_router


routers = _PayRouters((admin_router, app_router, notify_router))
