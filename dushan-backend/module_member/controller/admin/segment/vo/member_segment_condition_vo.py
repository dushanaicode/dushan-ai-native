from typing import Annotated, Any

from pydantic import Field

from framework.common.schemas import BaseVO


class MemberSegmentConditionVO(BaseVO):
    """管理后台 - 会员动态分群单条条件 VO。"""

    field: Annotated[str, Field(..., min_length=1, max_length=64, description="会员属性字段")]
    operator: Annotated[str, Field(..., min_length=1, max_length=32, description="比较操作符")]
    value: Annotated[Any, Field(default=None, description="比较值")]
