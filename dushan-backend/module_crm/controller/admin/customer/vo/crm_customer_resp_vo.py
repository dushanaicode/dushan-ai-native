from datetime import date, datetime
from typing import Literal, Self

from framework.common.contracts import SnowflakeIdStr
from framework.common.schemas import BaseVO
from module_crm.dal.dataobject.customer.crm_customer_do import CrmCustomerDO


class CrmCustomerRespVO(BaseVO):
    id: SnowflakeIdStr
    name: str
    source: str | None
    stage: Literal["LEAD", "CUSTOMER"]
    version: int
    converted_at: datetime | None
    next_follow_date: date | None
    due: Literal["overdue", "today", "future"] | None

    @classmethod
    def from_customer(cls, customer: CrmCustomerDO, today: date) -> Self:
        scheduled = customer.next_follow_date
        due = None
        if scheduled is not None:
            if scheduled < today:
                due = "overdue"
            elif scheduled == today:
                due = "today"
            else:
                due = "future"
        return cls(
            id=customer.id,
            name=customer.name,
            source=customer.source,
            stage=customer.stage,
            version=customer.version,
            converted_at=customer.converted_at,
            next_follow_date=scheduled,
            due=due,
        )
