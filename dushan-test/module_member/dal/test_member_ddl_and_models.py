from __future__ import annotations

import re
from datetime import UTC, datetime
from pathlib import Path

import pytest
from fastapi.routing import APIRoute, _iter_routes_with_context
from sqlalchemy import ForeignKeyConstraint, UniqueConstraint, insert, select, text
from sqlalchemy.dialects import mysql, postgresql, sqlite
from sqlalchemy.ext.asyncio import create_async_engine

from framework.common.enums.terminal_enum import TerminalEnum
from framework.starter_data_permission.core.data_permission_registry import DataPermissionRegistry
from framework.starter_database.ddl.ddl_cli import DdlCli
from framework.starter_database.ddl.ddl_exporter import DdlExporter
from framework.starter_database.model.base import Base
from framework.starter_database.model.json_array_contains import JsonArrayContains
from framework.starter_database.public import BaseDO
from framework.starter_web.public import RoutePolicy
from module_member.dal.dataobject.identity.member_identity_do import MemberIdentityDO
from module_member.dal.dataobject.user.member_user_do import MemberUserDO
from module_member.definitions.enums.config.member_point_expire_type_enum import (
    MemberPointExpireTypeEnum,
)
from module_member.definitions.enums.identity.member_identity_type_enum import (
    MemberIdentityTypeEnum,
)
from module_member.definitions.enums.level.member_experience_biz_type_enum import (
    MemberExperienceBizTypeEnum,
)
from module_member.definitions.enums.point.member_point_action_enum import MemberPointActionEnum
from module_member.definitions.enums.point.member_point_biz_type_enum import (
    MemberPointBizTypeEnum,
)
from module_member.definitions.enums.profile.member_profile_index_category_enum import (
    MemberProfileIndexCategoryEnum,
)
from module_member.definitions.enums.profile.member_profile_index_data_type_enum import (
    MemberProfileIndexDataTypeEnum,
)
from module_member.router import admin_router_main

pytestmark = pytest.mark.unit

ROOT = Path(__file__).resolve().parents[3]
SQL_ROOT = ROOT / "dushan-backend/sql"
DIALECTS = ("mysql", "tidb", "oceanbase", "postgresql", "opengauss", "kingbase", "dm")
MODULE_MENU_SEED_FILES = {
    "system": "mysql/system/03_system_menu_data_system.sql",
    "infra": "mysql/infra/02_system_menu_data_infra.sql",
    "member": "mysql/member/03_system_menu_data_member.sql",
}

EXPECTED_MEMBER_TABLES = frozenset(
    {
        "member_user",
        "member_identity",
        "member_address",
        "member_group",
        "member_tag",
        "member_config",
        "member_level",
        "member_level_record",
        "member_experience_record",
        "member_point_account",
        "member_point_record",
        "member_sign_in_config",
        "member_sign_in_record",
        "member_profile_index",
        "member_segment",
    }
)

EXPECTED_PAGE_COMPONENTS = {
    10000000200101: "member/user/index",
    10000000200201: "member/group/index",
    10000000200301: "member/tag/index",
    10000000200401: "member/level/index",
    10000000200501: "member/level-record/index",
    10000000200601: "member/experience-record/index",
    10000000200701: "member/config/index",
    10000000200801: "member/point-record/index",
    10000000200901: "member/sign-in-config/index",
    10000000201001: "member/sign-in-record/index",
    10000000201101: "member/profile-index/index",
    10000000201201: "member/segment/index",
}


def _load_member_models() -> list[type[BaseDO]]:
    DdlCli._import_models("module_member")
    models = [
        mapper.class_
        for mapper in Base.registry.mappers
        if mapper.class_.__module__.startswith("module_member.")
    ]
    return sorted(models, key=lambda cls: cls.__tablename__)


def _parse_menu_seed(relative_path: str) -> list[tuple[int, str, str, int, str, str]]:
    text = (SQL_ROOT / relative_path).read_text(encoding="utf-8")
    rows: list[tuple[int, str, str, int, str, str]] = []
    pattern = re.compile(
        r"^\((\d+),\s*'([^']*)',\s*'([^']*)',\s*\d+,\s*(\d+),\s*'[^']*',\s*'[^']*',\s*'([^']*)',"
        r".*?'(group|page|action)',\s*\d+,\s*NULL\)[,;]$"
    )
    for line in text.splitlines():
        matched = pattern.match(line.strip())
        if matched:
            rows.append(
                (
                    int(matched.group(1)),
                    matched.group(2),
                    matched.group(3),
                    int(matched.group(4)),
                    matched.group(5),
                    matched.group(6),
                )
            )
    return rows


def _parse_member_menus() -> list[tuple[int, str, str, int, str, str]]:
    return _parse_menu_seed(MODULE_MENU_SEED_FILES["member"])


def test_fifteen_member_models_inherit_base_and_follow_naming_and_comment_rules():
    """15 张会员表全部继承 BaseDO，具备完整注释、合规约束命名且零跨模块外键与无 ON UPDATE。"""
    models = _load_member_models()
    table_names = {cls.__tablename__ for cls in models}
    assert table_names == EXPECTED_MEMBER_TABLES
    assert len(models) == 15
    registry = DataPermissionRegistry(models)
    assert sum(len(cls.__table__.columns) for cls in models) == 219
    assert MemberUserDO.__table__.c.deletion_requested_at.nullable
    assert MemberUserDO.__table__.c.deletion_completed_at.nullable
    for cls in models:
        assert issubclass(cls, BaseDO), cls.__name__
        table = cls.__table__
        assert registry.require(table).public
        assert table.comment and table.comment.strip(), f"{table.name} 缺少表注释"
        for col in table.columns:
            assert col.comment and col.comment.strip(), f"{table.name}.{col.name} 缺少列注释"
        for constraint in table.constraints:
            if isinstance(constraint, UniqueConstraint):
                assert constraint.name and constraint.name.startswith("uq_"), (
                    f"{table.name} 唯一约束命名不合规：{constraint.name}"
                )
            elif isinstance(constraint, ForeignKeyConstraint):
                assert constraint.name and constraint.name.startswith("fk_"), (
                    f"{table.name} 外键命名不合规：{constraint.name}"
                )
                assert list(constraint.column_keys) == ["user_id"]
                assert [fk.target_fullname for fk in constraint.elements] == ["member_user.id"]
                for element in constraint.elements:
                    assert element.onupdate is None, (
                        f"{table.name}.{constraint.name} 禁止使用 ON UPDATE"
                    )
                    assert element.column.table.name in EXPECTED_MEMBER_TABLES, (
                        f"{table.name} 存在跨模块外键指向 {element.column.table.name}"
                    )
        for index in table.indexes:
            assert index.name and (index.name.startswith("ix_") or index.name.startswith("uq_")), (
                f"{table.name} 索引命名不合规：{index.name}"
            )

    assert sum(len(cls.__table__.foreign_key_constraints) for cls in models) == 7
    assert sum(len(cls.__table__.indexes) for cls in models) == 17
    assert (
        sum(
            isinstance(key, UniqueConstraint) for cls in models for key in cls.__table__.constraints
        )
        == 19
    )

    user_cols = set(MemberUserDO.__table__.columns.keys())
    assert "brokerage_enabled" not in user_cols
    assert "total_point" not in user_cols
    point_record_cols = set(Base.metadata.tables["member_point_record"].columns.keys())
    assert {
        "action",
        "remaining_point",
        "frozen_point",
        "expire_time",
        "biz_type",
        "biz_id",
        "balance_op_active_key",
        "admin_biz_active_key",
    }.issubset(point_record_cols)
    exp_record_cols = set(Base.metadata.tables["member_experience_record"].columns.keys())
    assert "active_key" in exp_record_cols
    address_table = Base.metadata.tables["member_address"]
    assert "default_active_key" in set(address_table.columns.keys())
    assert "uq_member_address_default" in {
        key.name for key in address_table.constraints if isinstance(key, UniqueConstraint)
    }
    segment_table = Base.metadata.tables["member_segment"]
    assert "version" in set(segment_table.columns.keys())
    level_table = Base.metadata.tables["member_level"]
    assert level_table.c.icon.type.length == 255
    assert level_table.c.background_url.type.length == 255
    assert MemberUserDO.__table__.c.avatar.type.length == 512
    assert MemberIdentityDO.__table__.c.identifier.type.length == 128


@pytest.mark.parametrize("dialect", DIALECTS)
def test_published_member_ddl_is_pure_lf_clean_and_self_contained(dialect: str):
    """七种方言的 00_module_member.sql 均为纯 LF、恰好 15 张表、无外键 ON UPDATE 且零外模块污染。"""
    path = SQL_ROOT / dialect / "member/00_module_member.sql"
    raw = path.read_bytes()
    assert b"\r\n" not in raw, f"{path} 包含 CRLF"
    text = raw.decode("utf-8")
    assert text.count("CREATE TABLE ") == 15
    assert "ON UPDATE" not in text.upper()
    assert "CREATE TABLE system_" not in text
    assert "CREATE TABLE infra_" not in text
    exporter = DdlExporter(Base.metadata, dialect)
    keys = ("CONSTRAINT ", "CREATE INDEX ", "CREATE UNIQUE INDEX ")
    expected_keys = [
        line.strip()
        for model in _load_member_models()
        for line in exporter._table(model.__table__).splitlines()
        if line.strip().startswith(keys)
    ]
    published_keys = [line.strip() for line in text.splitlines() if line.strip().startswith(keys)]
    assert len(published_keys) == 43
    assert sorted(published_keys) == sorted(expected_keys)
    for table_name in EXPECTED_MEMBER_TABLES:
        assert table_name in text, f"{dialect} DDL 缺少 {table_name}"


def test_member_ddl_exporter_and_json_array_contains_compile_across_dialects():
    """会员 DO 元数据与 JsonArrayContains 在各主流 SQLAlchemy 方言下均可正常编译。"""
    models = _load_member_models()
    for dialect in DIALECTS:
        exporter = DdlExporter(Base.metadata, dialect)
        for cls in models:
            ddl = exporter._table(cls.__table__)
            assert f"CREATE TABLE {cls.__tablename__}" in ddl or (
                f"CREATE TABLE `{cls.__tablename__}`" in ddl
            )

    stmt = select(MemberUserDO.id).where(JsonArrayContains(MemberUserDO.tag_ids, 1001))
    for dialect_impl in (mysql.dialect(), postgresql.dialect(), sqlite.dialect()):
        compiled = str(stmt.compile(dialect=dialect_impl))
        assert compiled


def test_member_seed_data_dicts_match_python_enums_one_to_one():
    """02_system_dict_data_member.sql 中 8 组字典值与对应 Python 枚举逐项一致。"""
    text = (SQL_ROOT / "mysql/member/02_system_dict_data_member.sql").read_text(encoding="utf-8")
    seeded_types = set(re.findall(r"\(102000000103\d{2},\s*'[^']+',\s*'([^']+)'", text))
    expected_enums = {
        "member_experience_biz_type": MemberExperienceBizTypeEnum,
        "member_point_biz_type": MemberPointBizTypeEnum,
        "member_point_action": MemberPointActionEnum,
        "member_point_expire_type": MemberPointExpireTypeEnum,
        "member_identity_type": MemberIdentityTypeEnum,
        "member_profile_index_category": MemberProfileIndexCategoryEnum,
        "member_profile_index_data_type": MemberProfileIndexDataTypeEnum,
        "terminal": TerminalEnum,
    }
    assert seeded_types == set(expected_enums)

    values_by_type: dict[str, set[str]] = {key: set() for key in expected_enums}
    for value, dict_type in re.findall(
        r"\(102000000203\d{2},\s*\d+,\s*'[^']+',\s*'([^']+)',\s*'([^']+)'", text
    ):
        values_by_type[dict_type].add(value)

    for dict_type, enum_cls in expected_enums.items():
        enum_values = {str(item.code) for item in enum_cls}
        assert values_by_type[dict_type] == enum_values, dict_type


@pytest.mark.parametrize("dialect", DIALECTS)
def test_member_core_seed_contains_oauth2_client_config_and_jobs(dialect: str):
    """01_member_data.sql 必须包含默认禁用的 member 客户端（合规图标、无固定密钥）、会员配置与定时任务。"""
    text = (SQL_ROOT / dialect / "member/01_member_data.sql").read_text(encoding="utf-8")
    assert "dushan-member-secret" not in text
    assert (
        text.count(
            "'member', '!UNINITIALIZED!', '渡山会员中心', 'https://localhost/favicon.ico', '默认会员端客户端', 0, 1,"
        )
        == 1
    )
    disabled = "FALSE" if dialect in {"postgresql", "opengauss", "kingbase"} else "0"
    assert text.count(f"(10400000020001, {disabled}, 0, 0, 0, 0, 0, 180,") == 1
    infra = (SQL_ROOT / dialect / "infra/01_infra_data.sql").read_text(encoding="utf-8")
    assert infra.count(", 1, 'system.sms.clean',") == 1
    ddl = (SQL_ROOT / dialect / "member/00_module_member.sql").read_text(encoding="utf-8")
    assert "deletion_completed_at " in ddl
    column = next(line for line in ddl.splitlines() if "deletion_retention_days INTEGER" in line)
    assert "DEFAULT 180" in column and "NOT NULL" in column
    for handler in (
        "member.point.expire",
        "member.segment.calculate",
        "member.user.delete",
        "member.user.retention.clean",
    ):
        assert text.count(f"'{handler}'") == 1
        assert f", 1, '{handler}'," in text


def test_member_menu_seed_matches_backend_permissions_kebab_components_and_role_grants():
    """菜单组件路径与规格第 5 节一致，权限码与后台路由 1:1 对应，只读/普通角色授权完整。"""
    menus = _parse_member_menus()
    assert len(menus) == 47

    groups = [row for row in menus if row[5] == "group"]
    pages = [row for row in menus if row[5] == "page"]
    actions = [row for row in menus if row[5] == "action"]
    assert len(groups) == 1 and groups[0][0] == 10000000200001
    assert {row[0]: row[4] for row in pages} == EXPECTED_PAGE_COMPONENTS
    assert len(actions) == 34

    seeded_permissions = {row[2] for row in actions}
    assert len(seeded_permissions) == 34

    backend_permissions: set[str] = set()
    for route, _ in _iter_routes_with_context(admin_router_main.routes):
        if not isinstance(route, APIRoute):
            continue
        policy = getattr(route.endpoint, RoutePolicy.ATTRIBUTE, None)
        assert policy is not None
        backend_permissions.update(policy.permissions)

    member_backend_permissions = {
        code for code in backend_permissions if code.startswith("member:")
    }
    cross_module_permissions = backend_permissions - member_backend_permissions

    assert seeded_permissions == member_backend_permissions
    assert "system:notification:send" in cross_module_permissions

    module_seed_permissions: dict[str, set[str]] = {}
    for code in sorted(cross_module_permissions):
        assert ":" in code, f"跨模块权限码缺少模块前缀：{code}"
        module_prefix = code.split(":", 1)[0]
        assert module_prefix in MODULE_MENU_SEED_FILES, f"未知的跨模块权限前缀：{code}"
        if module_prefix not in module_seed_permissions:
            module_seed_permissions[module_prefix] = {
                row[2] for row in _parse_menu_seed(MODULE_MENU_SEED_FILES[module_prefix]) if row[2]
            }
        assert code in module_seed_permissions[module_prefix], (
            f"跨模块权限码 {code} 未在 {MODULE_MENU_SEED_FILES[module_prefix]} 菜单种子中定义"
        )

    expected_readonly_member_ids = {
        row[0] for row in menus if row[5] in {"group", "page"} or row[2].endswith(":query")
    }
    assert len(expected_readonly_member_ids) == 25

    for dialect in DIALECTS:
        sys_sql = (SQL_ROOT / dialect / "system/01_system_data.sql").read_text(encoding="utf-8")
        for role_id in ("10100000040002", "10100000040003"):
            granted = {
                int(mid)
                for mid in re.findall(rf"\(\d+,\s*{role_id},\s*(1000000020\d{{4}}),", sys_sql)
            }
            assert granted == expected_readonly_member_ids, (dialect, role_id)


async def test_member_identity_extra_uses_json_none_as_null():
    """验证 member_identity.extra 配置 JSON(none_as_null=True)，写入 None 时落库为 SQL NULL。"""
    extra_col = MemberIdentityDO.__table__.c.extra
    assert extra_col.type.none_as_null is True

    now = datetime.now(UTC).replace(tzinfo=None)
    engine = create_async_engine("sqlite+aiosqlite:///:memory:")
    try:
        async with engine.begin() as conn:
            await conn.run_sync(
                lambda sync_conn: MemberIdentityDO.metadata.create_all(
                    sync_conn,
                    tables=[MemberUserDO.__table__, MemberIdentityDO.__table__],
                )
            )
            await conn.execute(
                insert(MemberUserDO).values(
                    id=1,
                    nickname="空扩展会员",
                    status=1,
                    credential_revision=1,
                    point=0,
                    experience=0,
                    tag_ids=[],
                    create_time=now,
                    update_time=now,
                )
            )
            await conn.execute(
                insert(MemberIdentityDO).values(
                    id=10,
                    user_id=1,
                    identity_type=1,
                    identifier="13800138000",
                    verified=True,
                    extra=None,
                    create_time=now,
                    update_time=now,
                )
            )
            row = (
                await conn.execute(
                    text("SELECT extra, typeof(extra) FROM member_identity WHERE id = 10")
                )
            ).one()
            assert row[0] is None
            assert row[1] == "null"
    finally:
        await engine.dispose()
