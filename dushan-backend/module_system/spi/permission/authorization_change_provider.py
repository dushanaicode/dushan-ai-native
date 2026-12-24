from typing import Protocol, runtime_checkable


@runtime_checkable
class AuthorizationChangeProvider(Protocol):
    """授权版本提交后通知可选的在岗业务。"""

    async def authorization_changed(self) -> None: ...
