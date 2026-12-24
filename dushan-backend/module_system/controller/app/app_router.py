from fastapi import APIRouter

from module_system.controller.app.announcement.app_announcement_controller import (
    app_announcement_controller,
)
from module_system.controller.app.notification.app_notice_message_controller import (
    app_notice_message_controller,
)

app_router = APIRouter()
app_router.include_router(app_notice_message_controller)
app_router.include_router(app_announcement_controller)
