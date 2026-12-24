from __future__ import annotations

from typing import Annotated

from pydantic import Field

from framework.common.schemas import BaseVO
from module_member.controller.admin.segment.vo.member_segment_condition_vo import (
    MemberSegmentConditionVO,
)


class MemberSegmentRuleExpressionVO(BaseVO):
    """管理后台 - 会员动态分群规则表达式树 VO。"""

    logical_operator: Annotated[str, Field(default="and", description="逻辑连接符，and 或 or")]
    conditions: Annotated[
        list[MemberSegmentConditionVO], Field(default_factory=list, description="当前层级条件列表")
    ]
    groups: Annotated[
        list[MemberSegmentRuleExpressionVO],
        Field(default_factory=list, description="嵌套规则子组列表"),
    ]


MemberSegmentRuleExpressionVO.model_rebuild()
