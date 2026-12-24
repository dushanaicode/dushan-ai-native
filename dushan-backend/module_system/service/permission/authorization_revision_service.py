from typing import Protocol, runtime_checkable


@runtime_checkable
class AuthorizationRevisionService(Protocol):
    async def current(self) -> int: ...

    async def lock_current(self) -> int: ...

    async def advance(self) -> None: ...
