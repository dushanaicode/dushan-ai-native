from fastapi import APIRouter

from module_im.controller.admin.config_controller import config_router
from module_im.controller.admin.conversation_controller import conversation_router
from module_im.controller.admin.message_controller import message_router
from module_im.controller.admin.service_controller import service_router

admin_router = APIRouter()
admin_router.include_router(conversation_router)
admin_router.include_router(message_router)
admin_router.include_router(config_router)
admin_router.include_router(service_router)
