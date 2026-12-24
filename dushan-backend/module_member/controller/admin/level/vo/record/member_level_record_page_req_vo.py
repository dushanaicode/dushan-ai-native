from typing import Annotated

from pydantic import Field

from framework.common.contracts import DateTimeRangeInput, SnowflakeIdInput
from framework.common.page import PageQuery


class MemberLevelRecordPageReqVO(PageQuery):
    """管理后台 - 会员等级记录分页 Request VO。"""

    user_id: Annotated[SnowflakeIdInput | None, Field(default=None, description="会员用户编号")]
    nickname: Annotated[str | None, Field(default=None, description="会员昵称，模糊匹配")]
    level_id: Annotated[SnowflakeIdInput | None, Field(default=None, description="等级编号")]
    create_time: Annotated[
        DateTimeRangeInput | None, Field(default=None, exclude=True, description="创建时间范围")
    ]
