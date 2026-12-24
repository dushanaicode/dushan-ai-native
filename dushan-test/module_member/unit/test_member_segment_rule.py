from __future__ import annotations

from datetime import datetime, timezone

import pytest
from sqlalchemy import select
from sqlalchemy.dialects import sqlite

from framework.common.exception import ServiceException
from framework.starter_database.ddl.ddl_dialects import DdlDialects
from module_member.controller.admin.segment.vo.member_segment_condition_vo import (
    MemberSegmentConditionVO,
)
from module_member.controller.admin.segment.vo.member_segment_rule_expression_vo import (
    MemberSegmentRuleExpressionVO,
)
from module_member.dal.dataobject.user.member_user_do import MemberUserDO
from module_member.definitions.constants.error_code_constants import ErrorCodeConstants
from module_member.service.segment.member_segment_service_impl import MemberSegmentServiceImpl


def _compile_sql(predicate, dialect_name: str = "sqlite") -> tuple[str, dict]:
    dialect = sqlite.dialect() if dialect_name == "sqlite" else DdlDialects.resolve(dialect_name)
    stmt = select(MemberUserDO.id)
    if predicate is not None:
        stmt = stmt.where(predicate)
    compiled = stmt.compile(dialect=dialect)
    return str(compiled), dict(compiled.params)


@pytest.mark.unit
def test_empty_root_rule_and_empty_nested_groups():
    """顶层空规则返回 None 匹配全量有效会员，空的嵌套子组应被忽略。"""
    service = MemberSegmentServiceImpl()

    empty_root = {"logical_operator": "and", "conditions": [], "groups": []}
    assert service.build_rule_predicate(empty_root) is None
    assert service.extract_rule_fields(empty_root) == frozenset()

    only_empty_groups = {
        "logical_operator": "OR",
        "conditions": [],
        "groups": [
            {"logical_operator": "and", "conditions": [], "groups": []},
            {
                "logical_operator": "or",
                "conditions": [],
                "groups": [{"logical_operator": "and", "conditions": [], "groups": []}],
            },
        ],
    }
    normalized = service.validate_rule_expression(only_empty_groups)
    assert normalized["logical_operator"] == "or"
    assert service.build_rule_predicate(only_empty_groups) is None
    assert service.extract_rule_fields(only_empty_groups) == frozenset()

    mixed_with_empty_group = MemberSegmentRuleExpressionVO(
        logical_operator="AND",
        conditions=[MemberSegmentConditionVO(field="point", operator="gte", value=100)],
        groups=[MemberSegmentRuleExpressionVO(logical_operator="or", conditions=[], groups=[])],
    )
    predicate = service.build_rule_predicate(mixed_with_empty_group)
    assert predicate is not None
    sql, params = _compile_sql(predicate)
    assert "member_user.point >=" in sql
    assert 100 in params.values()
    assert service.extract_rule_fields(mixed_with_empty_group) == frozenset({"point"})


@pytest.mark.unit
def test_nested_and_or_combinations_and_field_extraction():
    """支持多层 AND/OR 嵌套组合、雪花 ID 字符串归一化、日期 UTC 转换与递归字段提取。"""
    service = MemberSegmentServiceImpl()
    rule = {
        "logical_operator": "OR",
        "conditions": [
            {"field": "nickname", "operator": "contains", "value": "vip_100%"},
        ],
        "groups": [
            {
                "logical_operator": "AND",
                "conditions": [
                    {"field": "point", "operator": "gte", "value": 500},
                    {"field": "level_id", "operator": "eq", "value": "10001"},
                    {"field": "group_id", "operator": "in", "value": ["2001", "2002"]},
                    {
                        "field": "login_date",
                        "operator": "gte",
                        "value": "2026-06-01T08:00:00+08:00",
                    },
                ],
                "groups": [
                    {
                        "logical_operator": "OR",
                        "conditions": [
                            {"field": "tag_ids", "operator": "contains", "value": "9001"},
                            {"field": "experience", "operator": "gt", "value": 1000},
                        ],
                        "groups": [],
                    }
                ],
            }
        ],
    }

    predicate = service.build_rule_predicate(rule)
    assert predicate is not None
    sql, params = _compile_sql(predicate, "sqlite")
    assert "OR" in sql
    assert "AND" in sql
    assert "json_each" in sql
    assert "ESCAPE" in sql
    assert 500 in params.values()
    assert 10001 in params.values()
    assert [2001, 2002] in params.values()
    assert "9001" in params.values()
    assert datetime(2026, 6, 1, 0, 0, 0) in params.values()
    assert service.extract_rule_fields(rule) == frozenset(
        {"nickname", "point", "level_id", "group_id", "login_date", "tag_ids", "experience"}
    )


@pytest.mark.unit
@pytest.mark.parametrize("dialect_name", (*DdlDialects.names(), "sqlite"))
def test_tag_ids_rule_compiles_with_json_array_contains_on_all_dialects(dialect_name: str):
    """tag_ids 的 contains/not_contains/in/not_in 在七库方言与 SQLite 下均走 JsonArrayContains。"""
    service = MemberSegmentServiceImpl()
    rule = {
        "logical_operator": "and",
        "conditions": [
            {"field": "tag_ids", "operator": "contains", "value": "101"},
            {"field": "tag_ids", "operator": "not_contains", "value": "102"},
            {"field": "tag_ids", "operator": "in", "value": ["201", "202"]},
            {"field": "tag_ids", "operator": "not_in", "value": ["301"]},
        ],
        "groups": [],
    }
    predicate = service.build_rule_predicate(rule)
    assert predicate is not None
    sql, params = _compile_sql(predicate, dialect_name)
    assert "FIND_IN_SET" not in sql.upper()
    assert set(params.values()) == {"101", "102", "201", "202", "301"}


@pytest.mark.unit
def test_null_and_datetime_naive_operators():
    """支持 is_null / is_not_null 及多种 ISO 日期格式（含 Z 后缀与纯日期）。"""
    service = MemberSegmentServiceImpl()
    rule = {
        "logical_operator": "and",
        "conditions": [
            {"field": "level_id", "operator": "is_not_null", "value": None},
            {"field": "mobile", "operator": "is_null", "value": None},
            {"field": "birthday", "operator": "lte", "value": "2000-01-01"},
            {
                "field": "create_time",
                "operator": "lt",
                "value": datetime(2026, 12, 10, 12, 0, tzinfo=timezone.utc),
            },
        ],
        "groups": [],
    }
    predicate = service.build_rule_predicate(rule)
    assert predicate is not None
    sql, params = _compile_sql(predicate)
    assert "IS NOT NULL" in sql
    assert "IS NULL" in sql
    assert datetime(2000, 1, 1, 0, 0, 0) in params.values()
    assert datetime(2026, 12, 10, 12, 0, 0) in params.values()


@pytest.mark.unit
@pytest.mark.parametrize(
    "bad_rule",
    [
        {"logical_operator": "xor", "conditions": [], "groups": []},
        {
            "logical_operator": "and",
            "conditions": [{"field": "password", "operator": "eq", "value": "secret"}],
            "groups": [],
        },
        {
            "logical_operator": "and",
            "conditions": [{"field": "credential_revision", "operator": "eq", "value": "2"}],
            "groups": [],
        },
        {
            "logical_operator": "and",
            "conditions": [{"field": "deleted", "operator": "eq", "value": False}],
            "groups": [],
        },
        {
            "logical_operator": "and",
            "conditions": [
                {"field": "point; DROP TABLE member_user", "operator": "gt", "value": 1}
            ],
            "groups": [],
        },
        {
            "logical_operator": "and",
            "conditions": [{"field": "point", "operator": "contains", "value": "10"}],
            "groups": [],
        },
        {
            "logical_operator": "and",
            "conditions": [{"field": "tag_ids", "operator": "gt", "value": "100"}],
            "groups": [],
        },
        {
            "logical_operator": "and",
            "conditions": [{"field": "point", "operator": "eq", "value": True}],
            "groups": [],
        },
        {
            "logical_operator": "and",
            "conditions": [{"field": "point", "operator": "gte", "value": "not-an-int"}],
            "groups": [],
        },
        {
            "logical_operator": "and",
            "conditions": [{"field": "point", "operator": "in", "value": []}],
            "groups": [],
        },
        {
            "logical_operator": "and",
            "conditions": [{"field": "level_id", "operator": "is_null", "value": "1"}],
            "groups": [],
        },
        {
            "logical_operator": "and",
            "conditions": [{"field": "tag_ids", "operator": "contains", "value": ""}],
            "groups": [],
        },
        {
            "logical_operator": "and",
            "conditions": [{"field": "birthday", "operator": "gte", "value": "not-a-date"}],
            "groups": [],
        },
        {
            "logical_operator": "and",
            "conditions": [{"field": "nickname", "operator": "gt", "value": "a"}],
            "groups": [],
        },
    ],
)
def test_invalid_rules_raise_segment_rule_invalid(bad_rule: dict):
    """非法字段、敏感列、非法操作符或类型不匹配一律抛 SEGMENT_RULE_INVALID。"""
    service = MemberSegmentServiceImpl()
    with pytest.raises(ServiceException) as exc:
        service.validate_rule_expression(bad_rule)
    assert exc.value.error_code is ErrorCodeConstants.SEGMENT_RULE_INVALID

    with pytest.raises(ServiceException) as pred_exc:
        service.build_rule_predicate(bad_rule)
    assert pred_exc.value.error_code is ErrorCodeConstants.SEGMENT_RULE_INVALID


@pytest.mark.unit
@pytest.mark.parametrize(
    "value",
    [
        "2000-05-05T00:00:00",
        "2000-05-04T16:00:00Z",
        "2000-05-05T00:00:00+08:00",
        "20000505",
        "2000-W18-5",
        "2001-02-29",
        datetime(2000, 5, 5),
    ],
)
def test_segment_birthday_rejects_non_calendar_values(value):
    rule = {
        "logical_operator": "and",
        "conditions": [{"field": "birthday", "operator": "eq", "value": value}],
        "groups": [],
    }
    with pytest.raises(ServiceException) as exc:
        MemberSegmentServiceImpl().validate_rule_expression(rule)
    assert exc.value.error_code is ErrorCodeConstants.SEGMENT_RULE_INVALID


@pytest.mark.unit
def test_excessive_nesting_depth_rejected():
    """超过嵌套深度上限的规则树抛出 SEGMENT_RULE_INVALID。"""
    service = MemberSegmentServiceImpl()
    node: dict = {"logical_operator": "and", "conditions": [], "groups": []}
    for _ in range(12):
        node = {"logical_operator": "and", "conditions": [], "groups": [node]}
    with pytest.raises(ServiceException) as exc:
        service.validate_rule_expression(node)
    assert exc.value.error_code is ErrorCodeConstants.SEGMENT_RULE_INVALID
