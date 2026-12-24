from fastapi import APIRouter

from module_pay.controller.admin.app.app_controller import app_router
from module_pay.controller.admin.channel.channel_controller import channel_router
from module_pay.controller.admin.demo_order.demo_order_controller import (
    demo_order_router,
    mock_pay_router,
)
from module_pay.controller.admin.notice.notice_controller import notice_router
from module_pay.controller.admin.order.order_controller import mock_order_router, order_router
from module_pay.controller.admin.refund.refund_controller import refund_router

admin_router = APIRouter(prefix="/admin-api/pay")
admin_router.include_router(app_router)
admin_router.include_router(channel_router)
admin_router.include_router(order_router)
admin_router.include_router(refund_router)
admin_router.include_router(notice_router)
admin_router.include_router(demo_order_router)

mock_router = APIRouter(prefix=admin_router.prefix)
mock_router.include_router(mock_pay_router)
mock_router.include_router(mock_order_router)
