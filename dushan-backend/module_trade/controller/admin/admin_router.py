from fastapi import APIRouter

from module_trade.controller.admin.order_controller import order_router
from module_trade.controller.admin.refund_controller import refund_router

admin_router = APIRouter(prefix="/admin-api/trade")
admin_router.include_router(order_router)
admin_router.include_router(refund_router)
