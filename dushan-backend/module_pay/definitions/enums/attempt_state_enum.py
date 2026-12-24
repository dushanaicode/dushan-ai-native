from enum import StrEnum


class AttemptState(StrEnum):
    PREPARED = "PREPARED"
    SENDING = "SENDING"
    WAITING = "WAITING"
    CLOSING = "CLOSING"
    UNKNOWN = "UNKNOWN"
    PAID = "PAID"
    CLOSED = "CLOSED"
    FAILED = "FAILED"
