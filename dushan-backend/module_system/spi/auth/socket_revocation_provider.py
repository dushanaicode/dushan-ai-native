from typing import Protocol, runtime_checkable


@runtime_checkable
class SocketRevocationProvider(Protocol):
    """可选的 IM 投递端。只在会话族撤销提交后通知。"""

    async def invalidate(self, family_id: str) -> None: ...
