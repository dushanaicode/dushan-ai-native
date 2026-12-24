from typing import Annotated

from pydantic import Field

from framework.common.page import PageQuery


class MemberUserSimplePageReqVO(PageQuery):
    """管理后台 - 会员用户精简分页查询 Request VO。"""

    keyword: Annotated[
        str | None,
        Field(
            default=None,
            max_length=50,
            description="关键词，按会员昵称模糊匹配或完整 11 位手机号精确匹配",
        ),
    ]
