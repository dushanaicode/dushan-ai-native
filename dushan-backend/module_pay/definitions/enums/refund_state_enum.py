from enum import StrEnum


class RefundState(StrEnum):
    PREPARED = "PREPARED"
    SENDING = "SENDING"
    PROCESSING = "PROCESSING"
    UNKNOWN = "UNKNOWN"
    SUCCESS = "SUCCESS"
    FAILED = "FAILED"
