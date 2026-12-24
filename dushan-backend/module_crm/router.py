from fastapi import APIRouter

from module_crm.controller.admin.admin_router import admin_router
from module_crm.controller.admin.bpm.bpm_controller import bpm_router

crm_router = APIRouter(prefix="/admin-api/crm")
crm_router.include_router(admin_router)
routers = [crm_router, bpm_router]
