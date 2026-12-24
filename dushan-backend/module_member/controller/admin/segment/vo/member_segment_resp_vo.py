from datetime import datetime
from typing import Annotated

from pydantic import Field

from framework.common.contracts import SnowflakeIdStr
from framework.common.schemas import BaseVO
from module_member.controller.admin.segment.vo.member_segment_rule_expression_vo import (
    MemberSegmentRuleExpressionVO,
)


class MemberSegmentRespVO(BaseVO):
    """管理后台 - 会员动态分群 Response VO。"""

    id: Annotated[SnowflakeIdStr, Field(..., description="分群编号")]
    name: Annotated[str, Field(..., description="分群名称")]
    description: Annotated[str | None, Field(default=None, description="分群描述")]
    rule_expression: Annotated[
        MemberSegmentRuleExpressionVO, Field(..., description="分群规则表达式")
    ]
    user_count: Annotated[int, Field(..., description="分群会员人数")]
    last_calculate_time: Annotated[
        datetime | None, Field(default=None, description="最后计算时间（UTC）")
    ]
    status: Annotated[int, Field(..., description="开启状态，参见 StatusEnum")]
    create_time: Annotated[datetime, Field(..., description="创建时间")]
