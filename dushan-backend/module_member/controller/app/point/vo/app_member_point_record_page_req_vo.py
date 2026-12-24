from typing import Annotated

from pydantic import Field

from framework.common.contracts import DateTimeRangeInput
from framework.common.page import PageQuery


class AppMemberPointRecordPageReqVO(PageQuery):
    """用户 App - 会员积分记录分页 Request VO。"""

    add_status: Annotated[
        bool | None, Field(default=None, description="是否获取积分：true 获取，false 消耗")
    ]
    create_time: Annotated[
        DateTimeRangeInput | None, Field(default=None, exclude=True, description="创建时间范围")
    ]
