from typing import Protocol, runtime_checkable

from framework.starter_security.public import LoginSession


@runtime_checkable
class ImRealtimeService(Protocol):
    async def notify_committed(
        self, *, sender: LoginSession, conversation_id: int, seq: int
    ) -> None: ...
