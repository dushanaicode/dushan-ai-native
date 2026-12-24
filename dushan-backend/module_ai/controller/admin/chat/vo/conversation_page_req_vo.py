from pydantic import Field

from framework.common.page import PageQuery


class ConversationPageReqVO(PageQuery):
    page: int = Field(ge=1, le=2147483647)
    page_size: int = Field(ge=1, le=100)
