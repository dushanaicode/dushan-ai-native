from enum import StrEnum


class NoticeState(StrEnum):
    PENDING = "PENDING"
    RUNNING = "RUNNING"
    RETRY = "RETRY"
    UNKNOWN = "UNKNOWN"
    DONE = "DONE"
    DEAD = "DEAD"
