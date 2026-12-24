from typing import Protocol, runtime_checkable


@runtime_checkable
class BpmNoticeService(Protocol):
    def pending(self, users: list[int]) -> None: ...

    def result(self, starter: int, status: str, copies: list[int]) -> None: ...
