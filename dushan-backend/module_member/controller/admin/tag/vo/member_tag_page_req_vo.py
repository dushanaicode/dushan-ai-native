from typing import Annotated

from pydantic import Field

from framework.common.contracts import DateTimeRangeInput
from framework.common.page import PageQuery


class MemberTagPageReqVO(PageQuery):
    """管理后台 - 会员标签分页查询 Request VO。"""

    name: Annotated[str | None, Field(default=None, description="标签名称，模糊匹配")]
    create_time: Annotated[
        DateTimeRangeInput | None, Field(default=None, exclude=True, description="创建时间范围")
    ]
