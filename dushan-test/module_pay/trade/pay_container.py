"""独立组装已冻结的 B 入口，不改变模块清单、公共路由和授权策略。"""

from dataclasses import replace
from unittest.mock import patch

from fastapi import APIRouter

from framework.starter_module.core.module_loader import ModuleLoader
from framework.starter_web.routing.router_registration import RouterRegistration
from module_pay.config.pay_settings import PaySettings
from module_pay.controller.admin.app.app_controller import app_router as apps
from module_pay.controller.admin.channel.channel_controller import channel_router
from module_pay.controller.admin.demo_order.demo_order_controller import (
    demo_order_router,
    mock_pay_router,
)
from module_pay.controller.admin.notice.notice_controller import notice_router
from module_pay.controller.admin.order.order_controller import mock_order_router, order_router
from module_pay.controller.admin.refund.refund_controller import refund_router
from module_pay.controller.app.order.order_controller import order_router as member_orders
from module_pay.controller.app.refund.refund_controller import refund_router as member_refunds


def registrations(settings: PaySettings):
    admin = APIRouter(prefix="/admin-api/pay")
    for router in (
        apps,
        channel_router,
        order_router,
        refund_router,
        notice_router,
        demo_order_router,
    ):
        admin.include_router(router)
    if settings.mode in ("dev", "test") and settings.mock_enabled:
        admin.include_router(mock_pay_router)
        admin.include_router(mock_order_router)
    member = APIRouter(prefix="/app-api/pay")
    member.include_router(member_orders)
    member.include_router(member_refunds)
    return RouterRegistration(admin), RouterRegistration(member)


def scan_business():
    load = ModuleLoader.load

    def modules(settings):
        resolved = []
        for item in load(settings):
            if item.definition.name == "pay":
                roots = tuple(
                    dict.fromkeys(
                        (
                            *item.definition.scan_roots,
                            "api",
                            "service",
                            "channel.mock",
                            "job",
                            "spi.demo",
                        )
                    )
                )
                item = replace(
                    item, definition=item.definition.model_copy(update={"scan_roots": roots})
                )
            resolved.append(item)
        return tuple(resolved)

    return patch.object(ModuleLoader, "load", side_effect=modules)
