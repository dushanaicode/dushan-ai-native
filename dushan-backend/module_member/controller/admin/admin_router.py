from fastapi import APIRouter

from module_member.controller.admin.address.member_address_controller import (
    member_address_controller,
)
from module_member.controller.admin.config.member_config_controller import member_config_controller
from module_member.controller.admin.group.member_group_controller import member_group_controller
from module_member.controller.admin.level.member_experience_record_controller import (
    member_experience_record_controller,
)
from module_member.controller.admin.level.member_level_controller import member_level_controller
from module_member.controller.admin.level.member_level_record_controller import (
    member_level_record_controller,
)
from module_member.controller.admin.point.member_point_record_controller import (
    member_point_record_controller,
)
from module_member.controller.admin.profile.member_profile_index_controller import (
    member_profile_index_controller,
)
from module_member.controller.admin.segment.member_segment_controller import (
    member_segment_controller,
)
from module_member.controller.admin.signin.member_sign_in_config_controller import (
    member_sign_in_config_controller,
)
from module_member.controller.admin.signin.member_sign_in_record_controller import (
    member_sign_in_record_controller,
)
from module_member.controller.admin.tag.member_tag_controller import member_tag_controller
from module_member.controller.admin.user.member_user_controller import member_user_controller

admin_router = APIRouter()
admin_router.include_router(member_user_controller)
admin_router.include_router(member_address_controller)
admin_router.include_router(member_group_controller)
admin_router.include_router(member_tag_controller)
admin_router.include_router(member_config_controller)
admin_router.include_router(member_level_controller)
admin_router.include_router(member_level_record_controller)
admin_router.include_router(member_experience_record_controller)
admin_router.include_router(member_point_record_controller)
admin_router.include_router(member_sign_in_config_controller)
admin_router.include_router(member_sign_in_record_controller)
admin_router.include_router(member_profile_index_controller)
admin_router.include_router(member_segment_controller)
