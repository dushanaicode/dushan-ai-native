from framework.starter_database.exception.after_commit_exception import AfterCommitException
from framework.starter_database.exception.database_exception import DatabaseException
from framework.starter_database.exception.transaction_outcome import TransactionOutcome
from framework.starter_job.definitions.constants.job_error_codes import JobErrorCodes
from framework.starter_job.definitions.enums.job_state import JobState
from framework.starter_job.exception.job_exception import JobException
from framework.starter_job.exception.job_result_unknown import JobResultUnknown

_DEFINITE_UNCOMMITTED_DB_OUTCOMES = frozenset(
    {
        TransactionOutcome.NOT_EXECUTED,
        TransactionOutcome.ROLLED_BACK,
    }
)
_SETTLEMENT_EXCEPTIONS = (
    BaseExceptionGroup,
    DatabaseException,
    JobException,
    JobResultUnknown,
    TimeoutError,
    ConnectionError,
)


class _ReadFailure(Exception):
    """仅直接原因是只读调用的根错误，其他异常仍须独立判定。"""


def _iter_exceptions(error: BaseException, *, read_only: bool = False):
    # 根异常和组成员分别判定。显式包装沿 cause 查找结果，诊断链只用于排除矛盾。
    visited: set[tuple[int, bool, bool]] = set()
    stack = [(error, True, read_only)]
    while stack:
        current, branch, read_root = stack.pop()
        key = (id(current), branch, read_root)
        if key in visited:
            continue
        visited.add(key)
        wrappers: set[int] = set()
        while True:
            cause = current.__cause__
            if current.__context__ is not None and current.__context__ is not cause:
                stack.append((current.__context__, False, False))
            if cause is None:
                break
            cause_is_read = isinstance(current, _ReadFailure)
            if not branch or isinstance(current, _SETTLEMENT_EXCEPTIONS) or id(current) in wrappers:
                stack.append((cause, False, cause_is_read))
                break
            wrappers.add(id(current))
            current, read_root = cause, cause_is_read
        yield current, branch, read_root
        if isinstance(current, BaseExceptionGroup):
            stack.extend((item, True, False) for item in current.exceptions)


def _classify_database_exception(error: DatabaseException) -> str:
    outcome = error.outcome
    committed = error.committed
    retryable = error.retryable
    if type(committed) is not bool or type(retryable) is not bool:
        return "unknown"
    if not isinstance(outcome, TransactionOutcome):
        return "unknown"
    if isinstance(error, AfterCommitException):
        if outcome is TransactionOutcome.COMMITTED and committed and not retryable:
            return "committed"
        return "unknown"
    if outcome is TransactionOutcome.COMMITTED:
        if committed and not retryable:
            return "committed"
        return "unknown"
    if outcome is TransactionOutcome.UNKNOWN:
        return "unknown"
    if outcome in _DEFINITE_UNCOMMITTED_DB_OUTCOMES:
        if committed:
            return "unknown"
        return "retryable" if retryable else "non_retryable"
    return "unknown"


def has_unknown_job_outcome(error: BaseException | None) -> bool:
    """判断异常链是否包含未知、缺失或自相矛盾的事务结果（不含单纯的提交后清理异常）。"""
    if error is None:
        return False
    db_kinds: set[str] = set()
    for current, _, _ in _iter_exceptions(error):
        if isinstance(current, JobResultUnknown):
            return True
        if isinstance(current, DatabaseException):
            kind = _classify_database_exception(current)
            if kind == "unknown":
                return True
            db_kinds.add(kind)
    return "committed" in db_kinds and bool(db_kinds - {"committed"})


def has_irreversible_job_outcome(error: BaseException | None, *, read_only: bool = False) -> bool:
    """已提交、未知或矛盾的终态不可恢复。仅只读操作本身可以没有事务终态。"""
    if error is None:
        return False
    for current, _, read_root in _iter_exceptions(error, read_only=read_only):
        if isinstance(current, (AfterCommitException, JobResultUnknown)):
            return True
        if isinstance(current, DatabaseException):
            if read_root and current.outcome is None and current.committed is False:
                continue
            if _classify_database_exception(current) in {"committed", "unknown"}:
                return True
    return False


def classify_job_failure(
    error: BaseException | None, *, execute_entered: bool
) -> tuple[JobState, bool]:
    """区分已确认失败与结果未知。开始执行后，每个分支都须有未生效的依据。"""
    if error is None:
        return JobState.UNKNOWN, False
    retryable = True
    for current, branch, _ in _iter_exceptions(error):
        if isinstance(current, BaseExceptionGroup):
            continue
        if isinstance(current, (JobResultUnknown, TimeoutError, ConnectionError)):
            return JobState.UNKNOWN, False
        if isinstance(current, DatabaseException):
            kind = _classify_database_exception(current)
            if kind in {"committed", "unknown"}:
                return JobState.UNKNOWN, False
            if kind == "non_retryable":
                retryable = False
        elif isinstance(current, JobException) and current.error_code in {
            JobErrorCodes.CAPACITY,
            JobErrorCodes.CLOSED,
        }:
            continue
        elif execute_entered and branch:
            return JobState.UNKNOWN, False
    return JobState.FAILED, retryable


def classify_job_error_state(error: BaseException) -> JobState:
    """异常钩子只处理未进入执行或已确认未生效的失败。"""
    state, _ = classify_job_failure(error, execute_entered=False)
    return state
