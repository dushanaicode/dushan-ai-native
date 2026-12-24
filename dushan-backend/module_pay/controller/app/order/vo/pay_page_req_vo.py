from pydantic import Field

from framework.common.page import PageQuery


class PayPageReqVO(PageQuery, validate_by_name=False):
    page: int = Field(ge=1)
    page_size: int = Field(ge=1)
