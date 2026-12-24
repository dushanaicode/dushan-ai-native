from __future__ import annotations

from collections.abc import Collection, Mapping
from typing import Any, Protocol, runtime_checkable

from sqlalchemy.sql.elements import ColumnElement

from framework.common.page import PageResult
from module_member.controller.admin.segment.vo.member_segment_page_req_vo import (
    MemberSegmentPageReqVO,
)
from module_member.controller.admin.segment.vo.member_segment_rule_expression_vo import (
    MemberSegmentRuleExpressionVO,
)
from module_member.controller.admin.segment.vo.member_segment_save_req_vo import (
    MemberSegmentSaveReqVO,
)
from module_member.controller.admin.segment.vo.member_segment_user_page_req_vo import (
    MemberSegmentUserPageReqVO,
)
from module_member.dal.dataobject.segment.member_segment_do import MemberSegmentDO
from module_member.service.segment.bo.member_segment_calculate_result_bo import (
    MemberSegmentCalculateResultBO,
)


@runtime_checkable
class MemberSegmentService(Protocol):
    """会员动态分群 Service 接口。"""

    async def create_segment(self, create_req_vo: MemberSegmentSaveReqVO) -> int:
        """创建动态分群并返回编号。"""
        ...

    async def update_segment(self, update_req_vo: MemberSegmentSaveReqVO) -> None:
        """更新动态分群并在提交后失效缓存。"""
        ...

    async def update_segment_status(self, segment_id: int, status: int) -> None:
        """锁定并仅更新动态分群状态，提交后失效缓存。"""
        ...

    async def delete_segment(self, segment_id: int) -> None:
        """软删除动态分群并在提交后失效缓存。"""
        ...

    async def get_segment(self, segment_id: int) -> MemberSegmentDO | None:
        """按编号查询动态分群。"""
        ...

    async def get_segment_page(
        self, page_req_vo: MemberSegmentPageReqVO
    ) -> PageResult[MemberSegmentDO]:
        """分页查询动态分群。"""
        ...

    async def get_segment_user_ids(self, segment_id: int) -> list[int]:
        """获取分群命中的有序会员编号列表（经缓存回源）。"""
        ...

    async def get_segment_user_id_page(
        self, page_req_vo: MemberSegmentUserPageReqVO
    ) -> PageResult[int]:
        """分页获取分群命中的会员编号。"""
        ...

    async def is_user_in_segment(self, user_id: int, segment_id: int) -> bool:
        """判断指定会员是否命中指定分群。"""
        ...

    async def clear_segment_cache(self, segment_id: int) -> None:
        """清除并重算单个分群缓存。"""
        ...

    async def calculate_segment(self, segment_id: int, *, incremental: bool = False) -> int:
        """计算单个分群并更新人数、计算时间与缓存，返回命中人数。"""
        ...

    async def calculate_segments(
        self, *, segment_id: int | None = None, incremental: bool = False
    ) -> MemberSegmentCalculateResultBO:
        """执行单分群或全部启用分群的全量/增量计算。"""
        ...

    async def invalidate_segments_by_fields(self, changed_fields: Collection[str]) -> int:
        """在当前事务内查出引用变更字段的启用分群并登记提交后清缓存。"""
        ...

    async def invalidate_all_enabled_segments(self) -> int:
        """会员创建或注销时登记提交后清理全部启用分群的缓存（含空规则分群）。"""
        ...

    def validate_rule_expression(
        self, rule_expression: Mapping[str, Any] | MemberSegmentRuleExpressionVO
    ) -> dict[str, Any]:
        """校验并归一化分群规则表达式 AST，非法时抛 SEGMENT_RULE_INVALID。"""
        ...

    def build_rule_predicate(
        self, rule_expression: Mapping[str, Any] | MemberSegmentRuleExpressionVO
    ) -> ColumnElement[bool] | None:
        """构造 SQLAlchemy 过滤谓词；顶层空规则返回 None。"""
        ...

    def extract_rule_fields(
        self, rule_expression: Mapping[str, Any] | MemberSegmentRuleExpressionVO
    ) -> frozenset[str]:
        """递归提取规则树中所有非空条件引用的会员属性字段名。"""
        ...
