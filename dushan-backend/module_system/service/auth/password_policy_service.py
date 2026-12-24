from typing import Protocol, runtime_checkable


@runtime_checkable
class PasswordPolicyService(Protocol):
    """设置新密码时统一执行当前密码策略。"""

    def validate_new_password(self, password: str, username: str | None) -> None: ...
