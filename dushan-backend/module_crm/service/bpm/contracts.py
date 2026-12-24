from collections.abc import Collection
from dataclasses import dataclass
from datetime import date, datetime
from typing import Protocol, runtime_checkable

BIZ_TYPE = "CRM_RECEIVABLE_SETTLE"
Submission = tuple[int, str]
PageContext = tuple[bool, int, dict[int, tuple[int | None, bool]]]


@dataclass(frozen=True, slots=True)
class ReceivableSnapshot:
    id: int
    customer_id: int
    customer_name: str
    entry_no: str
    title: str
    amount_fen: int
    due_date: date
    state: str
    closed_at: datetime | None


@dataclass(frozen=True, slots=True)
class Direct:
    """只允许调用者在当前事务内按原语义标收。"""


@dataclass(frozen=True, slots=True)
class Submitted:
    instance_id: int


@runtime_checkable
class BpmApprovalService(Protocol):
    async def page_context(self, receivable_ids: Collection[int]) -> PageContext: ...

    async def submit_or_direct(
        self, snapshot: ReceivableSnapshot, submission: Submission | None
    ) -> Direct | Submitted: ...

    async def require_no_pending(self, receivable_id: int) -> None: ...


@runtime_checkable
class CrmSettlementService(Protocol):
    async def lock_for_approval(self, receivable_id: int) -> ReceivableSnapshot: ...

    async def apply_approved(
        self, instance_id: int, expected_snapshot: ReceivableSnapshot
    ) -> datetime: ...
