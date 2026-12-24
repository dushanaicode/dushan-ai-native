from collections.abc import Iterable, Iterator

from framework.starter_database.exception.after_commit_exception import AfterCommitException
from framework.starter_database.exception.database_exception import DatabaseException
from framework.starter_database.exception.transaction_outcome import TransactionOutcome


def iter_transaction_errors(error: BaseException) -> Iterator[BaseException]:
    """遍历异常组、原因和隐式上下文。同一异常也可能经独立分支再次出现。"""
    visited: set[tuple[int, int]] = set()
    stack: list[tuple[BaseException, DatabaseException | None]] = [(error, None)]
    while stack:
        current, owner = stack.pop()
        key = (id(current), id(owner))
        if key in visited:
            continue
        visited.add(key)
        if isinstance(current, BaseExceptionGroup):
            stack.extend((child, owner) for child in current.exceptions)
        elif not _covered_by_transaction(current, owner):
            yield current

        # 即使当前节点已有结论，也要继续检查它关联的独立事务。
        parent = current if isinstance(current, DatabaseException) else None
        if current.__cause__ is not None:
            stack.append((current.__cause__, parent))
        if current.__context__ is not None:
            stack.append((current.__context__, parent))


def _covered_by_transaction(error: BaseException, owner: DatabaseException | None) -> bool:
    """已结算的原始驱动错误和收尾错误不代表另一笔未明事务。"""
    if owner is None or owner.outcome is None:
        return False
    if isinstance(error, (ConnectionError, TimeoutError)):
        # 只有直接的驱动异常受本次结算覆盖，附加异常组中的超时须独立判断。
        return error is owner.__cause__ or (owner.__cause__ is None and error is owner.__context__)
    if not isinstance(error, DatabaseException) or error.outcome is not None:
        return False
    if error.committed or error.retryable or "phase" not in error.context:
        return False
    phase = error.context["phase"]
    return phase == "close" or (
        phase == "after_commit" and owner.outcome is TransactionOutcome.COMMITTED
    )


def database_outcome(errors: Iterable[BaseException]) -> TransactionOutcome | None:
    """没有数据库异常时返回 None。独立未知或互相矛盾的结果均须待核。"""
    outcomes = set()
    for error in errors:
        if not isinstance(error, DatabaseException):
            continue
        outcome = error.outcome
        if not isinstance(outcome, TransactionOutcome) or outcome is TransactionOutcome.UNKNOWN:
            return TransactionOutcome.UNKNOWN
        committed = outcome is TransactionOutcome.COMMITTED
        if error.committed is not committed or type(error.retryable) is not bool:
            return TransactionOutcome.UNKNOWN
        if (committed and error.retryable) or (
            isinstance(error, AfterCommitException) and not committed
        ):
            return TransactionOutcome.UNKNOWN
        outcomes.add(outcome)
    if TransactionOutcome.COMMITTED in outcomes:
        return TransactionOutcome.COMMITTED if len(outcomes) == 1 else TransactionOutcome.UNKNOWN
    if TransactionOutcome.ROLLED_BACK in outcomes:
        return TransactionOutcome.ROLLED_BACK
    if TransactionOutcome.NOT_EXECUTED in outcomes:
        return TransactionOutcome.NOT_EXECUTED
    return None
