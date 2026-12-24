from __future__ import annotations

import re
from collections.abc import Collection, Mapping
from datetime import UTC, date, datetime, time
from typing import Any, override

from sqlalchemy import and_, or_, select
from sqlalchemy.sql.elements import ColumnElement

from framework.common.enums import StatusEnum
from framework.common.exception import IllegalArgumentException, ServiceException
from framework.common.page import DataPaginator, PageResult
from framework.starter_database.public import (
    DatabaseErrorCodes,
    DatabaseException,
    JsonArrayContains,
    SessionProvider,
    transactional,
)
from framework.starter_di.public import Inject, service
from module_member.controller.admin.segment.vo.member_segment_condition_vo import (
    MemberSegmentConditionVO,
)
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
from module_member.dal.cache.segment.member_segment_cache_dao import MemberSegmentCacheDAO
from module_member.dal.dataobject.segment.member_segment_do import MemberSegmentDO
from module_member.dal.dataobject.user.member_user_do import MemberUserDO
from module_member.dal.mapper.segment.member_segment_mapper import MemberSegmentMapper
from module_member.dal.mapper.user.member_user_mapper import MemberUserMapper
from module_member.definitions.constants.error_code_constants import ErrorCodeConstants
from module_member.service.segment.bo.member_segment_calculate_result_bo import (
    MemberSegmentCalculateResultBO,
)
from module_member.service.segment.member_segment_service import MemberSegmentService


@service(interface=MemberSegmentService)
class MemberSegmentServiceImpl(MemberSegmentService):
    """会员动态分群 Service 实现类。"""

    WRITE_FIELDS = frozenset({"name", "description", "rule_expression", "status"})
    MAX_RULE_DEPTH = 10
    INCREMENTAL_CHUNK_SIZE = 500
    _RULE_KEYS = frozenset({"logical_operator", "conditions", "groups"})
    _CONDITION_KEYS = frozenset({"field", "operator", "value"})
    _LOGICAL_OPERATORS = frozenset({"and", "or"})
    _NUMERIC_OPERATORS = frozenset(
        {"eq", "ne", "gt", "gte", "lt", "lte", "in", "not_in", "is_null", "is_not_null"}
    )
    _STRING_OPERATORS = frozenset(
        {"eq", "ne", "contains", "not_contains", "in", "not_in", "is_null", "is_not_null"}
    )
    _DATETIME_OPERATORS = frozenset(
        {"eq", "ne", "gt", "gte", "lt", "lte", "is_null", "is_not_null"}
    )
    _ARRAY_OPERATORS = frozenset({"contains", "not_contains", "in", "not_in"})
    _NUMERIC_COLUMNS = {
        "point": MemberUserDO.point,
        "experience": MemberUserDO.experience,
        "sex": MemberUserDO.sex,
        "status": MemberUserDO.status,
        "register_terminal": MemberUserDO.register_terminal,
    }
    _ID_COLUMNS = {
        "level_id": MemberUserDO.level_id,
        "group_id": MemberUserDO.group_id,
        "area_id": MemberUserDO.area_id,
    }
    _STRING_COLUMNS = {
        "nickname": MemberUserDO.nickname,
        "mobile": MemberUserDO.mobile,
        "email": MemberUserDO.email,
        "username": MemberUserDO.username,
        "name": MemberUserDO.name,
    }
    _DATETIME_COLUMNS = {
        "login_date": MemberUserDO.login_date,
        "create_time": MemberUserDO.create_time,
    }
    _ARRAY_COLUMNS = {
        "tag_ids": MemberUserDO.tag_ids,
    }
    _DECIMAL_INT_RE = re.compile(r"[0-9]{1,19}")

    segment_mapper: MemberSegmentMapper = Inject()
    member_user_mapper: MemberUserMapper = Inject()
    segment_cache_dao: MemberSegmentCacheDAO = Inject()
    database: SessionProvider = Inject()
    paginator: DataPaginator = Inject()

    @override
    async def create_segment(self, create_req_vo: MemberSegmentSaveReqVO) -> int:
        """校验名称唯一性与规则合法性并创建动态分群，并发重名映射为 SEGMENT_NAME_EXISTS。"""
        if create_req_vo.id is not None:
            raise IllegalArgumentException(
                msg="新增会员分群不能指定编号", message_key="member.segment.id_not_allowed"
            )
        try:
            return await self._create_segment_tx(create_req_vo)
        except DatabaseException as error:
            if error.error_code is DatabaseErrorCodes.UNIQUE_VIOLATION:
                existing = await self.segment_mapper.select_by_name(create_req_vo.name)
                if existing is not None:
                    raise ServiceException(ErrorCodeConstants.SEGMENT_NAME_EXISTS) from error
            raise

    @transactional
    async def _create_segment_tx(self, create_req_vo: MemberSegmentSaveReqVO) -> int:
        await self._validate_name_unique(None, create_req_vo.name)
        values = create_req_vo.to_write_dict(fields=self.WRITE_FIELDS, exclude_unset=False)
        values["rule_expression"] = self.validate_rule_expression(values["rule_expression"])
        segment = MemberSegmentDO(**values)
        await self.segment_mapper.insert(segment)
        return segment.id

    @override
    async def update_segment(self, update_req_vo: MemberSegmentSaveReqVO) -> None:
        """锁定分群、推进版本号并更新分群，提交后失效缓存。"""
        if update_req_vo.id is None:
            raise IllegalArgumentException(
                msg="修改会员分群必须指定编号", message_key="member.segment.id_required"
            )
        segment_id = update_req_vo.id
        try:
            await self._update_segment_tx(segment_id, update_req_vo)
        except DatabaseException as error:
            if error.error_code is DatabaseErrorCodes.UNIQUE_VIOLATION:
                existing = await self.segment_mapper.select_by_name(update_req_vo.name)
                if existing is not None and existing.id != segment_id:
                    raise ServiceException(ErrorCodeConstants.SEGMENT_NAME_EXISTS) from error
            raise

    @transactional
    async def _update_segment_tx(
        self, segment_id: int, update_req_vo: MemberSegmentSaveReqVO
    ) -> None:
        current = await self._lock_exists(segment_id)
        await self._validate_name_unique(segment_id, update_req_vo.name)
        values = update_req_vo.to_write_dict(fields=self.WRITE_FIELDS, exclude_unset=True)
        if "rule_expression" in values:
            values["rule_expression"] = self.validate_rule_expression(values["rule_expression"])
        values["version"] = current.version + 1
        await self.segment_mapper.update_by_id(MemberSegmentDO(id=segment_id, **values))
        self._invalidate_segment_after_commit(segment_id)

    @override
    @transactional
    async def update_segment_status(self, segment_id: int, status: int) -> None:
        """锁定分群并仅更新启用状态，推进版本号且提交后失效缓存。"""
        if isinstance(segment_id, bool) or not isinstance(segment_id, int) or segment_id <= 0:
            raise IllegalArgumentException(msg="会员分群编号必须为正整数")
        if isinstance(status, bool) or not isinstance(status, int):
            raise IllegalArgumentException(msg="会员分群状态必须为整数")
        if StatusEnum.get_by_code(status) is None:
            raise IllegalArgumentException(msg="会员分群状态不在允许范围内")
        current = await self._lock_exists(segment_id)
        if current.status == status:
            return
        await self.segment_mapper.update_by_id(
            MemberSegmentDO(id=segment_id, status=status, version=current.version + 1)
        )
        self._invalidate_segment_after_commit(segment_id)

    @override
    @transactional
    async def delete_segment(self, segment_id: int) -> None:
        """锁定分群后软删除，并在提交后失效缓存。"""
        await self._lock_exists(segment_id)
        await self.segment_mapper.delete_by_id(segment_id)
        self._invalidate_segment_after_commit(segment_id)

    @override
    async def get_segment(self, segment_id: int) -> MemberSegmentDO | None:
        """按编号查询动态分群。"""
        return await self.segment_mapper.select_by_id(segment_id)

    @override
    async def get_segment_page(
        self, page_req_vo: MemberSegmentPageReqVO
    ) -> PageResult[MemberSegmentDO]:
        """分页查询动态分群。"""
        return await self.segment_mapper.select_page(page_req_vo)

    @override
    async def get_segment_user_ids(self, segment_id: int) -> list[int]:
        """读取或回源计算分群命中的有序会员编号列表；禁用分群返回空列表。"""
        segment = await self._validate_exists(segment_id)
        if segment.status != StatusEnum.ENABLE.code:
            return []
        return await self.segment_cache_dao.get_or_load_user_ids(
            segment_id,
            lambda: self._query_matching_user_ids(segment.rule_expression),
        )

    @override
    async def get_segment_user_id_page(
        self, page_req_vo: MemberSegmentUserPageReqVO
    ) -> PageResult[int]:
        """按分页参数切片返回分群命中的会员编号列表。"""
        user_ids = await self.get_segment_user_ids(page_req_vo.id)
        return self.paginator.paginate_list(user_ids, page_req_vo)

    @override
    async def is_user_in_segment(self, user_id: int, segment_id: int) -> bool:
        """判断指定会员是否命中指定分群。"""
        user_ids = await self.get_segment_user_ids(segment_id)
        return user_id in user_ids

    @override
    async def clear_segment_cache(self, segment_id: int) -> None:
        """推进分群版本并清除缓存，启用状态时立即全量重算并刷新缓存与统计。"""
        is_enabled = await self._bump_version_and_clear_cache_tx(segment_id)
        if is_enabled:
            await self.calculate_segment(segment_id, incremental=False)

    @transactional
    async def _bump_version_and_clear_cache_tx(self, segment_id: int) -> bool:
        segment = await self._lock_exists(segment_id)
        await self.segment_mapper.update_by_id(
            MemberSegmentDO(id=segment_id, version=segment.version + 1)
        )
        self._invalidate_segment_after_commit(segment_id)
        return segment.status == StatusEnum.ENABLE.code

    @override
    async def calculate_segment(self, segment_id: int, *, incremental: bool = False) -> int:
        """按分群版本令牌与缓存代次栅栏计算分群；过期或被超越的结果同时放弃写库与发布缓存。"""
        claimed = await self._claim_calculate_version_tx(segment_id)
        if claimed is None:
            return 0
        claimed_version, rule_expression, last_calculate_time = claimed
        snapshot = await self.segment_cache_dao.capture_generation()
        # 在执行查询前采样计算时间，避免查询期间并发更新的会员被下次增量窗口漏算。
        calc_time = datetime.now(UTC).replace(tzinfo=None)
        cached_ids = (
            await self.segment_cache_dao.get_user_ids(segment_id)
            if incremental and last_calculate_time is not None
            else None
        )
        if cached_ids is not None and last_calculate_time is not None:
            user_ids = await self._query_incremental_user_ids(
                rule_expression, cached_ids, last_calculate_time
            )
        else:
            user_ids = await self._query_matching_user_ids(rule_expression)

        current_snapshot = await self.segment_cache_dao.capture_generation()
        if current_snapshot != snapshot:
            return 0

        async with self.database.transaction():
            updated = await self.segment_mapper.compare_and_update_stats(
                segment_id,
                expected_version=claimed_version,
                user_count=len(user_ids),
                last_calculate_time=calc_time,
            )
            if updated == 0:
                return 0
            self.database.after_commit(
                lambda sid=segment_id, uids=tuple(user_ids), snap=snapshot: (
                    self.segment_cache_dao.publish_user_ids(sid, uids, snap)
                ),
                required=True,
                name="member-segment-calculate-cache",
            )
        return len(user_ids)

    @transactional
    async def _claim_calculate_version_tx(
        self, segment_id: int
    ) -> tuple[int, dict[str, Any], datetime | None] | None:
        segment = await self._lock_exists(segment_id)
        if segment.status != StatusEnum.ENABLE.code:
            self._invalidate_segment_after_commit(segment_id)
            return None
        claimed_version = segment.version + 1
        await self.segment_mapper.update_by_id(
            MemberSegmentDO(id=segment_id, version=claimed_version)
        )
        return claimed_version, segment.rule_expression, segment.last_calculate_time

    @override
    async def calculate_segments(
        self, *, segment_id: int | None = None, incremental: bool = False
    ) -> MemberSegmentCalculateResultBO:
        """执行单分群或全部启用分群的计算任务。"""
        mode = "incremental" if incremental else "full"
        if segment_id is not None:
            matched = await self.calculate_segment(segment_id, incremental=incremental)
            return MemberSegmentCalculateResultBO(
                total_segments=1,
                calculated_segments=1,
                total_matched_users=matched,
                mode=mode,
            )
        active_segments = await self.segment_mapper.select_list_by_status(StatusEnum.ENABLE.code)
        total_matched = 0
        for segment in active_segments:
            total_matched += await self.calculate_segment(segment.id, incremental=incremental)
        return MemberSegmentCalculateResultBO(
            total_segments=len(active_segments),
            calculated_segments=len(active_segments),
            total_matched_users=total_matched,
            mode=mode,
        )

    @override
    @transactional
    async def invalidate_segments_by_fields(self, changed_fields: Collection[str]) -> int:
        """在事务内查出引用了变更字段的启用分群，登记提交后批量清缓存。"""
        target_fields = frozenset(field for field in changed_fields if field)
        if not target_fields:
            return 0
        active_segments = await self.segment_mapper.select_list_by_status(StatusEnum.ENABLE.code)
        affected_ids = tuple(
            segment.id
            for segment in active_segments
            if self.extract_rule_fields(segment.rule_expression) & target_fields
        )
        if affected_ids:
            self.database.after_commit(
                lambda ids=affected_ids: self.segment_cache_dao.delete_segments(ids),
                required=True,
                name="member-segment-field-cache",
            )
        return len(affected_ids)

    @override
    @transactional
    async def invalidate_all_enabled_segments(self) -> int:
        """会员创建或注销后失效全部启用分群的缓存，覆盖空规则分群。"""
        active_segments = await self.segment_mapper.select_list_by_status(StatusEnum.ENABLE.code)
        affected_ids = tuple(segment.id for segment in active_segments)
        if affected_ids:
            self.database.after_commit(
                lambda ids=affected_ids: self.segment_cache_dao.delete_segments(ids),
                required=True,
                name="member-segment-all-cache",
            )
        return len(affected_ids)

    @override
    def validate_rule_expression(
        self, rule_expression: Mapping[str, Any] | MemberSegmentRuleExpressionVO
    ) -> dict[str, Any]:
        """校验并归一化规则表达式树，非法结构、字段、操作符或值一律抛 SEGMENT_RULE_INVALID。"""
        return self._normalize_rule_node(rule_expression, depth=0)

    @override
    def build_rule_predicate(
        self, rule_expression: Mapping[str, Any] | MemberSegmentRuleExpressionVO
    ) -> ColumnElement[bool] | None:
        """校验规则并构造 SQLAlchemy 过滤谓词；顶层空规则返回 None，空嵌套子组忽略。"""
        normalized = self._normalize_rule_node(rule_expression, depth=0)
        return self._build_node_predicate(normalized)

    @override
    def extract_rule_fields(
        self, rule_expression: Mapping[str, Any] | MemberSegmentRuleExpressionVO
    ) -> frozenset[str]:
        """递归提取规则表达式树中引用的会员属性字段集合。"""
        normalized = self._normalize_rule_node(rule_expression, depth=0)
        fields: set[str] = set()
        self._collect_fields(normalized, fields)
        return frozenset(fields)

    def _invalidate_segment_after_commit(self, segment_id: int) -> None:
        self.database.after_commit(
            lambda sid=segment_id: self.segment_cache_dao.delete_segment(sid),
            required=True,
            name="member-segment-cache",
        )

    async def _validate_exists(self, segment_id: int) -> MemberSegmentDO:
        segment = await self.segment_mapper.select_by_id(segment_id)
        if segment is None:
            raise ServiceException(ErrorCodeConstants.SEGMENT_NOT_EXISTS)
        return segment

    async def _lock_exists(self, segment_id: int) -> MemberSegmentDO:
        segment = await self.segment_mapper.select_by_id_for_update(segment_id)
        if segment is None:
            raise ServiceException(ErrorCodeConstants.SEGMENT_NOT_EXISTS)
        return segment

    async def _validate_name_unique(self, segment_id: int | None, name: str) -> None:
        existing = await self.segment_mapper.select_by_name(name)
        if existing is not None and existing.id != segment_id:
            raise ServiceException(ErrorCodeConstants.SEGMENT_NAME_EXISTS)

    async def _query_matching_user_ids(
        self, rule_expression: Mapping[str, Any] | MemberSegmentRuleExpressionVO
    ) -> list[int]:
        predicate = self.build_rule_predicate(rule_expression)
        stmt = select(MemberUserDO.id)
        if predicate is not None:
            stmt = stmt.where(predicate)
        stmt = stmt.order_by(MemberUserDO.id.asc())
        result = await self.member_user_mapper.read_from_primary(stmt)
        return [int(uid) for uid in result.scalars().all()]

    async def _query_incremental_user_ids(
        self,
        rule_expression: Mapping[str, Any] | MemberSegmentRuleExpressionVO,
        cached_ids: Collection[int],
        since: datetime,
    ) -> list[int]:
        predicate = self.build_rule_predicate(rule_expression)
        with self.database.options(include_deleted=True):
            changed_result = await self.member_user_mapper.read(
                select(MemberUserDO.id).where(MemberUserDO.update_time >= since)
            )
        changed_ids = [int(uid) for uid in changed_result.scalars().all()]
        if not changed_ids:
            return sorted({int(uid) for uid in cached_ids})

        matched_changed: set[int] = set()
        for start in range(0, len(changed_ids), self.INCREMENTAL_CHUNK_SIZE):
            chunk = changed_ids[start : start + self.INCREMENTAL_CHUNK_SIZE]
            clauses: list[ColumnElement[bool]] = [MemberUserDO.id.in_(chunk)]
            if predicate is not None:
                clauses.append(predicate)
            matched_result = await self.member_user_mapper.read(
                select(MemberUserDO.id).where(*clauses)
            )
            matched_changed.update(int(uid) for uid in matched_result.scalars().all())

        merged = ({int(uid) for uid in cached_ids} - set(changed_ids)) | matched_changed
        return sorted(merged)

    def _normalize_rule_node(
        self, node: Mapping[str, Any] | MemberSegmentRuleExpressionVO, *, depth: int
    ) -> dict[str, Any]:
        if depth > self.MAX_RULE_DEPTH:
            raise ServiceException(ErrorCodeConstants.SEGMENT_RULE_INVALID)
        if isinstance(node, MemberSegmentRuleExpressionVO):
            raw: Mapping[str, Any] = {
                "logical_operator": node.logical_operator,
                "conditions": node.conditions,
                "groups": node.groups,
            }
        elif isinstance(node, Mapping):
            if set(node.keys()) - self._RULE_KEYS:
                raise ServiceException(ErrorCodeConstants.SEGMENT_RULE_INVALID)
            raw = node
        else:
            raise ServiceException(ErrorCodeConstants.SEGMENT_RULE_INVALID)

        raw_op = raw.get("logical_operator", "and")
        if not isinstance(raw_op, str) or raw_op.lower() not in self._LOGICAL_OPERATORS:
            raise ServiceException(ErrorCodeConstants.SEGMENT_RULE_INVALID)
        logical_operator = raw_op.lower()

        raw_conditions = raw.get("conditions", [])
        raw_groups = raw.get("groups", [])
        if not isinstance(raw_conditions, list) or not isinstance(raw_groups, list):
            raise ServiceException(ErrorCodeConstants.SEGMENT_RULE_INVALID)

        conditions = [self._normalize_condition(cond) for cond in raw_conditions]
        groups = [self._normalize_rule_node(group, depth=depth + 1) for group in raw_groups]
        return {
            "logical_operator": logical_operator,
            "conditions": conditions,
            "groups": groups,
        }

    def _normalize_condition(
        self, condition: Mapping[str, Any] | MemberSegmentConditionVO
    ) -> dict[str, Any]:
        if isinstance(condition, MemberSegmentConditionVO):
            raw: Mapping[str, Any] = {
                "field": condition.field,
                "operator": condition.operator,
                "value": condition.value,
            }
        elif isinstance(condition, Mapping):
            if set(condition.keys()) - self._CONDITION_KEYS:
                raise ServiceException(ErrorCodeConstants.SEGMENT_RULE_INVALID)
            raw = condition
        else:
            raise ServiceException(ErrorCodeConstants.SEGMENT_RULE_INVALID)

        field = raw.get("field")
        operator = raw.get("operator")
        value = raw.get("value")
        if not isinstance(field, str) or not isinstance(operator, str):
            raise ServiceException(ErrorCodeConstants.SEGMENT_RULE_INVALID)

        normalized_value = self._validate_and_normalize_value(field, operator, value)
        return {"field": field, "operator": operator, "value": normalized_value}

    def _validate_and_normalize_value(self, field: str, operator: str, value: Any) -> Any:
        if field in self._NUMERIC_COLUMNS:
            return self._validate_numeric_value(operator, value, allow_str=False)
        if field in self._ID_COLUMNS:
            parsed = self._validate_numeric_value(operator, value, allow_str=True)
            if isinstance(parsed, list):
                return [str(item) for item in parsed]
            return None if parsed is None else str(parsed)
        if field in self._STRING_COLUMNS:
            return self._validate_string_value(operator, value)
        if field == "birthday" or field in self._DATETIME_COLUMNS:
            return self._normalize_temporal_value(field, operator, value)
        if field in self._ARRAY_COLUMNS:
            return self._validate_array_value(operator, value)
        raise ServiceException(ErrorCodeConstants.SEGMENT_RULE_INVALID)

    def _validate_numeric_value(self, operator: str, value: Any, *, allow_str: bool) -> Any:
        if operator not in self._NUMERIC_OPERATORS:
            raise ServiceException(ErrorCodeConstants.SEGMENT_RULE_INVALID)
        if operator in {"is_null", "is_not_null"}:
            if value is not None:
                raise ServiceException(ErrorCodeConstants.SEGMENT_RULE_INVALID)
            return None
        if operator in {"in", "not_in"}:
            if not isinstance(value, list) or not value:
                raise ServiceException(ErrorCodeConstants.SEGMENT_RULE_INVALID)
            return [self._parse_int(item, allow_str=allow_str) for item in value]
        return self._parse_int(value, allow_str=allow_str)

    def _validate_string_value(self, operator: str, value: Any) -> Any:
        if operator not in self._STRING_OPERATORS:
            raise ServiceException(ErrorCodeConstants.SEGMENT_RULE_INVALID)
        if operator in {"is_null", "is_not_null"}:
            if value is not None:
                raise ServiceException(ErrorCodeConstants.SEGMENT_RULE_INVALID)
            return None
        if operator in {"in", "not_in"}:
            if not isinstance(value, list) or not value:
                raise ServiceException(ErrorCodeConstants.SEGMENT_RULE_INVALID)
            return [self._parse_string(item, non_empty=False) for item in value]
        return self._parse_string(value, non_empty=operator in {"contains", "not_contains"})

    def _normalize_temporal_value(self, field: str, operator: str, value: Any) -> str | None:
        if operator not in self._DATETIME_OPERATORS:
            raise ServiceException(ErrorCodeConstants.SEGMENT_RULE_INVALID)
        if operator in {"is_null", "is_not_null"}:
            if value is not None:
                raise ServiceException(ErrorCodeConstants.SEGMENT_RULE_INVALID)
            return None
        if field == "birthday":
            if not isinstance(value, str):
                raise ServiceException(ErrorCodeConstants.SEGMENT_RULE_INVALID)
            try:
                birthday = date.fromisoformat(value)
            except ValueError as error:
                raise ServiceException(ErrorCodeConstants.SEGMENT_RULE_INVALID) from error
            if birthday.isoformat() != value:
                raise ServiceException(ErrorCodeConstants.SEGMENT_RULE_INVALID)
            return value
        return self._parse_datetime(value).isoformat()

    def _validate_array_value(self, operator: str, value: Any) -> Any:
        if operator not in self._ARRAY_OPERATORS:
            raise ServiceException(ErrorCodeConstants.SEGMENT_RULE_INVALID)
        if operator in {"in", "not_in"}:
            if not isinstance(value, list) or not value:
                raise ServiceException(ErrorCodeConstants.SEGMENT_RULE_INVALID)
            return [self._parse_tag_value(item) for item in value]
        return self._parse_tag_value(value)

    def _build_node_predicate(self, node: Mapping[str, Any]) -> ColumnElement[bool] | None:
        clauses: list[ColumnElement[bool]] = [
            self._build_condition_predicate(cond) for cond in node["conditions"]
        ]
        for group in node["groups"]:
            sub_predicate = self._build_node_predicate(group)
            if sub_predicate is not None:
                clauses.append(sub_predicate)
        if not clauses:
            return None
        if len(clauses) == 1:
            return clauses[0]
        return or_(*clauses) if node["logical_operator"] == "or" else and_(*clauses)

    def _build_condition_predicate(self, cond: Mapping[str, Any]) -> ColumnElement[bool]:
        field = cond["field"]
        operator = cond["operator"]
        value = cond["value"]

        if field in self._NUMERIC_COLUMNS:
            column = self._NUMERIC_COLUMNS[field]
            return self._build_comparable_predicate(column, operator, value)
        if field in self._ID_COLUMNS:
            column = self._ID_COLUMNS[field]
            bound = (
                [self._parse_int(item, allow_str=True) for item in value]
                if isinstance(value, list)
                else (None if value is None else self._parse_int(value, allow_str=True))
            )
            return self._build_comparable_predicate(column, operator, bound)
        if field in self._STRING_COLUMNS:
            column = self._STRING_COLUMNS[field]
            if operator == "contains":
                return column.icontains(value, autoescape=True, escape="\\")
            if operator == "not_contains":
                return ~column.icontains(value, autoescape=True, escape="\\")
            return self._build_comparable_predicate(column, operator, value)
        if field == "birthday":
            bound = None if value is None else datetime.combine(date.fromisoformat(value), time.min)
            return self._build_comparable_predicate(MemberUserDO.birthday, operator, bound)
        if field in self._DATETIME_COLUMNS:
            column = self._DATETIME_COLUMNS[field]
            bound = None if value is None else self._parse_datetime(value)
            return self._build_comparable_predicate(column, operator, bound)
        if field in self._ARRAY_COLUMNS:
            column = self._ARRAY_COLUMNS[field]
            if operator == "contains":
                return JsonArrayContains(column, value)
            if operator == "not_contains":
                return ~JsonArrayContains(column, value)
            if operator == "in":
                return or_(*(JsonArrayContains(column, item) for item in value))
            if operator == "not_in":
                return and_(*(~JsonArrayContains(column, item) for item in value))
        raise ServiceException(ErrorCodeConstants.SEGMENT_RULE_INVALID)

    @staticmethod
    def _build_comparable_predicate(column: Any, operator: str, value: Any) -> ColumnElement[bool]:
        if operator == "eq":
            return column == value
        if operator == "ne":
            return column != value
        if operator == "gt":
            return column > value
        if operator == "gte":
            return column >= value
        if operator == "lt":
            return column < value
        if operator == "lte":
            return column <= value
        if operator == "in":
            return column.in_(value)
        if operator == "not_in":
            return column.notin_(value)
        if operator == "is_null":
            return column.is_(None)
        if operator == "is_not_null":
            return column.is_not(None)
        raise ServiceException(ErrorCodeConstants.SEGMENT_RULE_INVALID)

    @classmethod
    def _parse_int(cls, value: Any, *, allow_str: bool) -> int:
        if isinstance(value, bool):
            raise ServiceException(ErrorCodeConstants.SEGMENT_RULE_INVALID)
        if type(value) is int:
            return value
        if allow_str and isinstance(value, str) and cls._DECIMAL_INT_RE.fullmatch(value):
            return int(value)
        raise ServiceException(ErrorCodeConstants.SEGMENT_RULE_INVALID)

    @staticmethod
    def _parse_string(value: Any, *, non_empty: bool) -> str:
        if not isinstance(value, str):
            raise ServiceException(ErrorCodeConstants.SEGMENT_RULE_INVALID)
        if non_empty and not value:
            raise ServiceException(ErrorCodeConstants.SEGMENT_RULE_INVALID)
        return value

    @staticmethod
    def _parse_datetime(value: Any) -> datetime:
        if isinstance(value, datetime):
            dt = value
        elif isinstance(value, str) and value:
            try:
                dt = datetime.fromisoformat(value.replace("Z", "+00:00"))
            except ValueError as error:
                raise ServiceException(ErrorCodeConstants.SEGMENT_RULE_INVALID) from error
        else:
            raise ServiceException(ErrorCodeConstants.SEGMENT_RULE_INVALID)
        if dt.tzinfo is not None:
            return dt.astimezone(UTC).replace(tzinfo=None)
        return dt

    @staticmethod
    def _parse_tag_value(value: Any) -> str:
        if isinstance(value, bool):
            raise ServiceException(ErrorCodeConstants.SEGMENT_RULE_INVALID)
        if isinstance(value, str) and value:
            return value
        if type(value) is int and value > 0:
            return str(value)
        raise ServiceException(ErrorCodeConstants.SEGMENT_RULE_INVALID)

    @classmethod
    def _collect_fields(cls, node: Mapping[str, Any], target: set[str]) -> None:
        for cond in node["conditions"]:
            target.add(cond["field"])
        for group in node["groups"]:
            cls._collect_fields(group, target)
