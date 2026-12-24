from typing import Annotated

from pydantic import StringConstraints

from module_crm.controller.admin.customer.vo.crm_customer_convert_req_vo import (
    CrmCustomerConvertReqVO,
)


class CrmCustomerUpdateReqVO(CrmCustomerConvertReqVO):
    name: Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=128)]
    source: Annotated[str, StringConstraints(strip_whitespace=True, max_length=64)] | None
