from fastapi import APIRouter

from module_infra.controller.app.file.app_file_controller import app_file_controller

# 创建 App 端二级路由器
app_router = APIRouter()

# 包含三级路由（控制器）
app_router.include_router(app_file_controller)
