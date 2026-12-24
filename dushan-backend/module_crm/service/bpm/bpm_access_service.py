from collections.abc import Collection
from typing import Protocol, runtime_checkable

LEDGER = ("crm:customer:query", "crm:receivable:query")
RULE = ("bpm:rule:query",)
UPDATE = (*RULE, "bpm:rule:update")
SETTLE = (*LEDGER, "crm:receivable:settle")
MINE = (*LEDGER, "bpm:instance:query")
WITHDRAW = (*MINE, "bpm:instance:withdraw")
TODO = (*LEDGER, "bpm:task:todo")
HANDLE = (*TODO, "bpm:task:handle")
DONE = (*LEDGER, "bpm:task:done")
COPY = (*LEDGER, "bpm:cc:query")
TERMINATE = (*RULE, *LEDGER, "bpm:instance:terminate")


@runtime_checkable
class BpmAccessService(Protocol):
    def account(self) -> int: ...

    async def require(self, required: tuple[str, ...]) -> tuple[int, set[str]]: ...

    async def revision(self) -> int: ...

    async def verify(self, revision: int) -> None: ...

    async def full_admin(self, uid: int, codes: set[str]) -> bool: ...

    async def enabled(self, ids: Collection[int]) -> dict[int, str]: ...

    async def eligible(self, ids: Collection[int], required: tuple[str, ...]) -> set[int]: ...

    async def validate(self, ids: Collection[int], required: tuple[str, ...]) -> None: ...
