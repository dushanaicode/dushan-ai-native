from framework.starter_database.exception.transaction_outcome import TransactionOutcome
from framework.starter_mq.public import MessageResultUnknown, MQErrorCodes, MQException
from framework.starter_security.bizlog.transaction_errors import (
    database_outcome,
    iter_transaction_errors,
)

_DEFINITE_MQ_REJECTION_CODES = frozenset(
    {
        MQErrorCodes.CONFIGURATION,
        MQErrorCodes.CLOSED,
        MQErrorCodes.CAPACITY,
        MQErrorCodes.DECLARATION,
        MQErrorCodes.INVALID,
        MQErrorCodes.AUTHENTICATION,
        MQErrorCodes.CONFLICT,
    }
)


def enqueue_error_outcome(error: BaseException) -> TransactionOutcome | None:
    """只有无独立未知、无矛盾的提交证据才可用于站内信核对。"""
    errors = tuple(iter_transaction_errors(error))
    for current in errors:
        if isinstance(current, (MessageResultUnknown, TimeoutError, ConnectionError)):
            return TransactionOutcome.UNKNOWN
        if (
            isinstance(current, MQException)
            and current.error_code not in _DEFINITE_MQ_REJECTION_CODES
        ):
            return TransactionOutcome.UNKNOWN
    return database_outcome(errors)


def is_uncertain_enqueue_error(error: BaseException) -> bool:
    """异步入队只有确认未生效才允许重试，已提交也不可重复投递。"""
    return enqueue_error_outcome(error) in (
        TransactionOutcome.UNKNOWN,
        TransactionOutcome.COMMITTED,
    )
