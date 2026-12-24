from fastapi import APIRouter

from module_pay.controller.app.order.order_controller import order_router
from module_pay.controller.app.refund.refund_controller import refund_router

app_router = APIRouter(prefix="/app-api/pay")
app_router.include_router(order_router)
app_router.include_router(refund_router)
