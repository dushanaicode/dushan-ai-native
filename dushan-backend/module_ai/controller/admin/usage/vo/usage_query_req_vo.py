from pydantic import Field

from framework.common.page import PageQuery
from module_ai.controller.admin.usage.vo.usage_filter_req_vo import UsageFilterReqVO


class UsageQueryReqVO(UsageFilterReqVO, PageQuery):
    page: int = Field(ge=1, le=2147483647)
    page_size: int = Field(ge=1, le=100)
