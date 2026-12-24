from typing import Annotated

from pydantic import Field

from framework.common.contracts import SnowflakeIdInput
from framework.common.schemas.request import IdListReqVO


class NoticeMessageUpdateReadReqVO(IdListReqVO):
    """管理后台 - 站内信批量标记已读 Request VO（单次最多 100 个编号）。"""

    ids: Annotated[
        list[SnowflakeIdInput],
        Field(min_length=1, max_length=100, description="站内信编号列表，单次最多 100 个"),
    ]
