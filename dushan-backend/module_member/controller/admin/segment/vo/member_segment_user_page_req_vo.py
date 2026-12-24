from typing import Annotated

from pydantic import Field

from framework.common.contracts import SnowflakeIdInput
from framework.common.page import PageQuery


class MemberSegmentUserPageReqVO(PageQuery):
    """管理后台 - 分群成员编号分页查询 Request VO。"""

    id: Annotated[SnowflakeIdInput, Field(..., description="分群编号")]
