from enum import StrEnum


class OrderState(StrEnum):
    OPEN = "OPEN"
    CLOSING = "CLOSING"
    PAID = "PAID"
    CLOSED = "CLOSED"
    REFUNDING = "REFUNDING"
    REFUNDED = "REFUNDED"
