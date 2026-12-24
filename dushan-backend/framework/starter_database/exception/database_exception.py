from framework.common.exception.exceptions.server_exception import ServerException
from framework.starter_database.definitions.constants.database_error_codes import DatabaseErrorCodes
from framework.starter_database.exception.transaction_outcome import TransactionOutcome


class DatabaseException(ServerException):
    """数据库失败仅保留安全分类，原始 SQL、参数和驱动异常不属于公开诊断契约。"""

    default_error_code = DatabaseErrorCodes.ERROR
    retryable = False
    committed = False
    outcome: TransactionOutcome | None = None

    def set_outcome(self, outcome: TransactionOutcome) -> "DatabaseException":
        if not isinstance(outcome, TransactionOutcome):
            raise ValueError(f"未登记的事务结果：{outcome!r}")
        if (
            self.outcome is TransactionOutcome.COMMITTED
            and outcome is not TransactionOutcome.COMMITTED
        ):
            raise ValueError("已提交事务结果不能降级")
        if self.outcome is TransactionOutcome.UNKNOWN and outcome in {
            TransactionOutcome.NOT_EXECUTED,
            TransactionOutcome.ROLLED_BACK,
        }:
            raise ValueError("提交结果未知的事务不能降级为未执行或已回滚")
        self.outcome = outcome
        self.context["outcome"] = outcome.value
        if outcome is TransactionOutcome.COMMITTED:
            self.committed = True
            self.retryable = False
        elif outcome is TransactionOutcome.UNKNOWN:
            self.committed = False
            self.retryable = False
        else:
            self.committed = False
        return self

    def __safe_diagnostic__(self):
        """为日志和第三方追踪生成无 traceback、cause、context 引用的快照。"""
        safe = type(self)(error_code=self.error_code)
        safe.context = {
            key: value
            for key, value in self.context.items()
            if key in {"category", "sqlstate", "vendor_code", "dialect", "phase"}
        }
        if self.outcome is not None:
            safe.set_outcome(self.outcome)
        safe.retryable = self.retryable
        safe.committed = self.committed
        return safe
