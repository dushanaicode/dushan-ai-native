from fastapi import APIRouter

from module_system.controller.admin.admin_router import admin_router
from module_system.controller.app.app_router import app_router

admin_router_main = APIRouter(prefix="/admin-api/system")
admin_router_main.include_router(admin_router)
app_router_main = APIRouter(prefix="/app-api/system")
app_router_main.include_router(app_router)
routers = [admin_router_main, app_router_main]
