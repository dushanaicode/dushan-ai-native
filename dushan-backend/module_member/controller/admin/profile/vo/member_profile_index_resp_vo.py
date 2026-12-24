from datetime import datetime
from typing import Annotated, Any

from pydantic import Field

from framework.common.contracts import SnowflakeIdStr
from framework.common.schemas import BaseVO


class MemberProfileIndexRespVO(BaseVO):
    """管理后台 - 会员画像指标 Response VO。"""

    id: Annotated[SnowflakeIdStr, Field(..., description="画像指标编号")]
    code: Annotated[str, Field(..., description="指标编码")]
    name: Annotated[str, Field(..., description="指标名称")]
    category: Annotated[str, Field(..., description="指标分类")]
    data_type: Annotated[str, Field(..., description="数据类型")]
    source_type: Annotated[str, Field(..., description="数据来源类型")]
    source_config: Annotated[
        dict[str, Any] | None, Field(default=None, description="数据来源配置（JSON）")
    ]
    description: Annotated[str | None, Field(default=None, description="指标描述")]
    status: Annotated[int, Field(..., description="开启状态")]
    create_time: Annotated[datetime, Field(..., description="创建时间")]
