from fastapi import APIRouter

from module_member.controller.app.address.app_member_address_controller import (
    app_member_address_controller,
)
from module_member.controller.app.auth.app_member_auth_controller import (
    app_member_auth_controller,
)
from module_member.controller.app.level.app_member_experience_record_controller import (
    app_member_experience_record_controller,
)
from module_member.controller.app.level.app_member_level_controller import (
    app_member_level_controller,
)
from module_member.controller.app.point.app_member_point_record_controller import (
    app_member_point_record_controller,
)
from module_member.controller.app.signin.app_member_sign_in_config_controller import (
    app_member_sign_in_config_controller,
)
from module_member.controller.app.signin.app_member_sign_in_record_controller import (
    app_member_sign_in_record_controller,
)
from module_member.controller.app.social.app_social_user_controller import (
    app_social_user_controller,
)
from module_member.controller.app.user.app_member_user_controller import (
    app_member_user_controller,
)

app_router = APIRouter()
app_router.include_router(app_member_auth_controller)
app_router.include_router(app_member_user_controller)
app_router.include_router(app_member_address_controller)
app_router.include_router(app_social_user_controller)
app_router.include_router(app_member_level_controller)
app_router.include_router(app_member_experience_record_controller)
app_router.include_router(app_member_point_record_controller)
app_router.include_router(app_member_sign_in_config_controller)
app_router.include_router(app_member_sign_in_record_controller)
