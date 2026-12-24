from typing import Annotated

from pydantic import Field

from framework.common.contracts import SnowflakeIdInput
from framework.common.schemas import BaseRequestVO


class MemberProfileIndexListReqVO(BaseRequestVO):
    """管理后台 - 会员画像指标列表查询 Request VO。"""

    ids: Annotated[
        list[SnowflakeIdInput] | None,
        Field(default=None, description="画像指标编号列表；省略时返回全部指标"),
    ]
