from typing import Protocol, runtime_checkable


@runtime_checkable
class RichTextPolicyService(Protocol):
    """按配置净化保存或落库前的富文本。"""

    def sanitize(self, value: str) -> str: ...
