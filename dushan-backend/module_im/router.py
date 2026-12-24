from fastapi import APIRouter

from module_im.controller.admin.admin_router import admin_router
from module_im.controller.app.service_controller import service_router

admin_router_main = APIRouter(prefix="/admin-api/im")
admin_router_main.include_router(admin_router)
app_router_main = APIRouter(prefix="/app-api/im")
app_router_main.include_router(service_router)
routers = [admin_router_main, app_router_main]
