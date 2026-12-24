from fastapi import APIRouter

from module_ai.controller.admin.chat.chat_controller import chat_router
from module_ai.controller.admin.model.model_controller import model_router
from module_ai.controller.admin.provider.provider_controller import provider_router
from module_ai.controller.admin.tool.tool_controller import tool_router
from module_ai.controller.admin.usage.usage_controller import usage_router

admin_router = APIRouter(prefix="/admin-api/ai")
admin_router.include_router(chat_router)
admin_router.include_router(model_router)
admin_router.include_router(provider_router)
admin_router.include_router(tool_router)
admin_router.include_router(usage_router)
