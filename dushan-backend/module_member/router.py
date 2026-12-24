from fastapi import APIRouter

from module_member.controller.admin.admin_router import admin_router
from module_member.controller.app.app_router import app_router

admin_router_main = APIRouter(prefix="/admin-api/member")
admin_router_main.include_router(admin_router)
app_router_main = APIRouter(prefix="/app-api/member")
app_router_main.include_router(app_router)
routers = [admin_router_main, app_router_main]
