from typing import override

from framework.starter_di.public import service
from framework.starter_web.security.rich_text_sanitizer import RichTextSanitizer
from module_system.service.security.rich_text_policy_service import RichTextPolicyService


@service(interface=RichTextPolicyService)
class RichTextPolicyServiceImpl(RichTextPolicyService):
    @override
    def sanitize(self, value: str) -> str:
        return RichTextSanitizer.clean(value)
