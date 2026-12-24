from fastapi import APIRouter

from module_trade.controller.app.order_controller import order_router
from module_trade.controller.app.refund_controller import refund_router

app_router = APIRouter(prefix="/app-api/trade")
app_router.include_router(order_router)
app_router.include_router(refund_router)
