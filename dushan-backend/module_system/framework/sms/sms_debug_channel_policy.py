from __future__ import annotations

from module_system.definitions.enums.sms.sms_scene_enum import SmsSceneEnum
from module_system.definitions.enums.sms.sms_template_type_enum import SmsTemplateTypeEnum

VERIFICATION_TEMPLATE_CODES: frozenset[str] = frozenset(
    code.strip().lower() for code in SmsSceneEnum.get_all_template_codes()
)


def is_verification_template(template_type: int, template_code: str) -> bool:
    """判断模板是否属于验证码类型或内置验证码业务场景。"""
    return (
        template_type == SmsTemplateTypeEnum.VERIFICATION_CODE.code
        or template_code.strip().lower() in VERIFICATION_TEMPLATE_CODES
    )
