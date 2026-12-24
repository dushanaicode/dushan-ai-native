from enum import StrEnum


class RefundReason(StrEnum):
    CUSTOMER_REQUEST = "CUSTOMER_REQUEST"
    ORDER_ERROR = "ORDER_ERROR"
