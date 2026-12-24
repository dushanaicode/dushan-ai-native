from framework.starter_database.definitions.constants.database_error_codes import DatabaseErrorCodes
from framework.starter_database.exception.database_exception import DatabaseException
from framework.starter_database.exception.transaction_outcome import TransactionOutcome


class AfterCommitException(DatabaseException):
    """事务已经提交，后续资源清理或动作失败；调用方不能按已回滚重试写入。"""

    default_error_code = DatabaseErrorCodes.AFTER_COMMIT_FAILED
    committed = True
    outcome = TransactionOutcome.COMMITTED

    def __init__(self, *args, **kwargs) -> None:
        super().__init__(*args, **kwargs)
        self.set_outcome(TransactionOutcome.COMMITTED)

    def set_outcome(self, outcome: TransactionOutcome) -> "AfterCommitException":
        if outcome is not TransactionOutcome.COMMITTED:
            raise ValueError("AfterCommitException 只能表示已提交结果")
        super().set_outcome(outcome)
        return self
