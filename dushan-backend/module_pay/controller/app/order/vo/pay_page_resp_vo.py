from typing import Generic, TypeVar

from framework.common.page import PageResult
from module_pay.definitions.constants.pay_types import Count

T = TypeVar("T")


class PayPageRespVO(PageResult[T], Generic[T]):
    items: list[T]
    total: Count
