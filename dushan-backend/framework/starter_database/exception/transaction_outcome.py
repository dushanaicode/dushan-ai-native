from enum import StrEnum


class TransactionOutcome(StrEnum):
    """受管数据库事务终态；禁止将已提交或提交结果未知降级为可重试回滚。"""

    NOT_EXECUTED = "not_executed"
    ROLLED_BACK = "rolled_back"
    COMMITTED = "committed"
    UNKNOWN = "unknown"
