from typing import Annotated

from pydantic import StringConstraints

from framework.common.schemas import BaseRequestVO


class CrmCustomerCreateReqVO(BaseRequestVO):
    name: Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=128)]
    source: Annotated[str, StringConstraints(strip_whitespace=True, max_length=64)] | None = None
