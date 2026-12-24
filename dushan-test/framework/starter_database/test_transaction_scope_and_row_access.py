import asyncio
from datetime import UTC, datetime
from types import SimpleNamespace
from uuid import uuid4

import pytest
from sqlalchemy import (
    Column,
    ForeignKey,
    Index,
    Integer,
    MetaData,
    String,
    Table,
    delete,
    event,
    insert,
    or_,
    select,
    true,
    update,
)
from sqlalchemy.dialects import mysql as mysql_dialect
from sqlalchemy.dialects import postgresql as postgresql_dialect
from sqlalchemy.dialects import sqlite as sqlite_dialect
from sqlalchemy.exc import InvalidRequestError, NoReferencedTableError
from sqlalchemy.ext.asyncio import create_async_engine
from sqlalchemy.orm import Mapped, Session, load_only, mapped_column

from fixtures.config_factory import ConfigFactory
from fixtures.database_fixtures import (
    TARGETS,
    bind_database_engine,
    database_checkout,
    owned_tables,
    resolve_database_target_url,
    verified_lifespan,
)
from framework.starter_data_permission.definitions.constants.data_permission_error_codes import (
    DataPermissionErrorCodes,
)
from framework.starter_data_permission.exception.data_permission_exception import (
    DataPermissionException,
)
from framework.starter_database.config.database_settings import DatabaseSettings
from framework.starter_database.definitions.constants.database_error_codes import (
    DatabaseErrorCodes,
)
from framework.starter_database.definitions.constants.row_access_error_codes import (
    RowAccessErrorCodes,
)
from framework.starter_database.exception.database_exception import DatabaseException
from framework.starter_database.model.base_do import BaseDO
from framework.starter_database.query.row_access_policy import RowAccessPolicy
from framework.starter_database.repository.base_mapper import BaseMapper
from framework.starter_database.session.session_provider import SessionProvider
from server.starter_server import StarterServer


def _sqlite_settings(primary_path, *, extra_sources=(), dynamic_enabled=False):
    values = ConfigFactory.values()["config"]["models"]["database"]
    values.update(
        enabled=True,
        health_check_enabled=False,
        slow_query_enabled=False,
        dynamic_enabled=dynamic_enabled,
        replication_check_enabled=False,
    )
    values["sources"] = [
        {
            "name": "primary",
            "url": f"sqlite+aiosqlite:///{primary_path.as_posix()}",
            "role": "primary",
            "weight": 100,
            "pool": None,
            "tls": None,
        },
        *extra_sources,
    ]
    return DatabaseSettings.model_validate(values)


class _ScopedRule:
    """最小受控行规则，直接表达表公开性、动作授权与当前部门过滤条件。"""

    def __init__(self, configs, *, allowed_ops, current_dept_getter):
        self.configs = {cfg.table.key: cfg for cfg in configs}
        self.allowed_ops = allowed_ops
        self.current_dept_getter = current_dept_getter
        self.registry = SimpleNamespace(
            entries=self.configs,
            require=lambda table: self.configs[table.key],
            require_mapper=lambda mapper: self.configs[mapper.local_table.key],
            validate_statement=self._validate,
        )

    def _validate(self, statement):
        from sqlalchemy.sql import visitors

        found = set()
        for node in visitors.iterate(statement):
            if isinstance(node, Table) and node.key in self.configs:
                found.add(node._deannotate())
        return found

    @staticmethod
    def failure(reason):
        code = (
            DataPermissionErrorCodes.WRITE
            if reason is RowAccessErrorCodes.WRITE
            else DataPermissionErrorCodes.DENIED
            if reason is RowAccessErrorCodes.DENIED
            else DataPermissionErrorCodes.CONFIGURATION
        )
        return DataPermissionException(code)

    def scope_key(self):
        return ("dept", self.current_dept_getter())

    def public_scope_key(self):
        return ("public", tuple(sorted((k, tuple(sorted(v))) for k, v in self.allowed_ops.items())))

    @staticmethod
    def requires_scope(config):
        return not config.public

    def authorize_action(self, config, operation):
        if operation not in self.allowed_ops.get(config.table.key, ()):
            raise self.failure(RowAccessErrorCodes.DENIED)

    def validate_row(self, config, row, operation):
        if not config.public and row.get("dept_id") != self.current_dept_getter():
            raise self.failure(RowAccessErrorCodes.WRITE)

    def validate_change(self, config, row, changed):
        if not config.public and row.get("dept_id") != self.current_dept_getter():
            raise self.failure(RowAccessErrorCodes.WRITE)

    def condition(self, config, operation, *, orm=False, entity=None):
        self.authorize_action(config, operation)
        if config.public:
            return true()
        dept = self.current_dept_getter()
        if orm:
            target = config.model if entity is None else entity
            return target.dept_id == dept
        return config.table.c.dept_id == dept


@pytest.mark.parametrize("target", TARGETS, ids=lambda t: t["name"])
async def test_cross_department_predicate_write_only_locks_visible_rows_while_explicit_pk_rejects(
    target, tmp_path
):
    """业务条件写仅锁定并修改本部门可见行；显式越界主键（含混批）仍整批原子拒绝。"""
    url = resolve_database_target_url(target, tmp_path / "dept_lock.sqlite")
    values = ConfigFactory.values()["config"]["models"]["database"]
    values.update(enabled=True, health_check_enabled=False, slow_query_enabled=False)
    values["sources"] = [
        {"name": "primary", "url": url, "role": "primary", "weight": 100, "pool": None, "tls": None}
    ]
    suffix = uuid4().hex[:12]
    md = MetaData()
    table = Table(
        f"dept_pred_{suffix}",
        md,
        Column("id", Integer, primary_key=True),
        Column("dept_id", String(16), nullable=False),
        Column("category", String(32), nullable=False),
        Column("val", Integer, nullable=False),
        Index(f"idx_dept_pred_{suffix}_dept_cat", "dept_id", "category"),
    )
    cfg = SimpleNamespace(table=table, model=None, public=False, authority_columns=("dept_id",))
    current_dept = "d1"
    rule = _ScopedRule(
        (cfg,),
        allowed_ops={table.key: {"select", "insert", "update", "delete"}},
        current_dept_getter=lambda: current_dept,
    )
    database = SessionProvider(DatabaseSettings.model_validate(values))
    schema = create_async_engine(url)
    checkout = database_checkout(target)
    bind_database_engine(schema.sync_engine, checkout)
    async with owned_tables(schema, md):
        async with schema.begin() as conn:
            await conn.execute(
                insert(table),
                [
                    {"id": 1, "dept_id": "d1", "category": "shared", "val": 10},
                    {"id": 2, "dept_id": "d1", "category": "other", "val": 10},
                    {"id": 3, "dept_id": "d2", "category": "shared", "val": 10},
                ],
            )
        async with verified_lifespan(database.lifespan(), checkout):
            with database.use_session_policy(RowAccessPolicy((rule,))):
                # 1. 业务条件写命中跨部门同谓词：只更新本部门记录，不误拒。
                scoped_selects: list[bool] = []
                engine = database._registry.entries["primary"].engine

                def listener(c, cur, stmt, params, ctx, em):
                    if stmt.lstrip().upper().startswith("SELECT"):
                        scoped_selects.append("dept_id" in stmt)

                async with database.transaction() as session:
                    # 在当前事务取得连接、完成归属核验后才观察业务写入。
                    assert await session.scalar(select(1)) == 1
                    event.listen(engine.sync_engine, "before_cursor_execute", listener)
                    try:
                        result = await session.execute(
                            update(table).where(table.c.category == "shared").values(val=20)
                        )
                        assert result.rowcount == 1
                    finally:
                        event.remove(engine.sync_engine, "before_cursor_execute", listener)

                # 预检锁查询必须携带部门过滤条件，不能按裸业务谓词全锁。
                assert len(scoped_selects) == 1, "部门预检必须恰好执行一次"
                assert scoped_selects[0], "部门预检缺少部门过滤条件"

                async with schema.connect() as conn:
                    rows = dict((await conn.execute(select(table.c.id, table.c.val))).all())
                assert rows == {1: 20, 2: 10, 3: 10}

                # 2. 显式越界主键与混批仍必须整批原子拒绝。
                for bad_stmt in (
                    update(table).where(table.c.id == 3).values(val=99),
                    update(table).where(table.c.id.in_([1, 3])).values(val=99),
                    update(table).where(or_(table.c.id == 1, table.c.id == 3)).values(val=99),
                    delete(table).where(table.c.id == 3),
                    delete(table).where(table.c.id.in_([1, 3])),
                ):
                    with pytest.raises(DataPermissionException) as caught:
                        async with database.transaction() as session:
                            await session.execute(bad_stmt)
                    assert caught.value.error_code is DataPermissionErrorCodes.WRITE

                async with schema.connect() as conn:
                    rows = dict((await conn.execute(select(table.c.id, table.c.val))).all())
                assert rows == {1: 20, 2: 10, 3: 10}

                # 3. 支持真实行锁的数据库（MySQL/PostgreSQL）：d2 锁住行 3 时，d1 业务谓词写不阻塞。
                if target["name"] in {"mysql", "postgresql"}:
                    async with asyncio.timeout(5.0):
                        async with schema.begin() as blocker:
                            await blocker.execute(
                                select(table.c.id).where(table.c.id == 3).with_for_update()
                            )
                            async with asyncio.timeout(2.0):
                                async with database.transaction() as session:
                                    res = await session.execute(
                                        update(table)
                                        .where(table.c.category == "shared")
                                        .values(val=30)
                                    )
                                    assert res.rowcount == 1
                    async with schema.connect() as conn:
                        rows = dict((await conn.execute(select(table.c.id, table.c.val))).all())
                    assert rows == {1: 30, 2: 10, 3: 10}

                # 4. 业务条件删除同样仅删本部门匹配行。
                async with database.transaction() as session:
                    deleted = await session.execute(
                        delete(table).where(table.c.category == "shared")
                    )
                    assert deleted.rowcount == 1
                async with schema.connect() as conn:
                    remaining = sorted((await conn.execute(select(table.c.id))).scalars().all())
                assert remaining == [2, 3]


@pytest.mark.parametrize("target", TARGETS, ids=lambda t: t["name"])
async def test_non_base_public_table_rejects_native_dialect_conflict_insert(target, tmp_path):
    """非 BaseDO 公开表仅授予 insert 时，原生方言冲突更新写必须被拒绝，普通插入保持可用。"""
    if target["name"] not in {"sqlite", "mysql", "postgresql"}:
        pytest.skip("原生冲突写测试针对 sqlite/mysql/postgresql 方言构造器")
    url = resolve_database_target_url(target, tmp_path / "nonbase_conflict.sqlite")
    values = ConfigFactory.values()["config"]["models"]["database"]
    values.update(enabled=True, health_check_enabled=False, slow_query_enabled=False)
    values["sources"] = [
        {"name": "primary", "url": url, "role": "primary", "weight": 100, "pool": None, "tls": None}
    ]
    suffix = uuid4().hex[:12]
    md = MetaData()
    table = Table(
        f"pub_nonbase_{suffix}",
        md,
        Column("id", Integer, primary_key=True),
        Column("val", String(32), nullable=False),
    )
    cfg = SimpleNamespace(table=table, model=None, public=True, authority_columns=())
    rule = _ScopedRule(
        (cfg,),
        allowed_ops={table.key: {"insert"}},
        current_dept_getter=lambda: "d1",
    )
    database = SessionProvider(DatabaseSettings.model_validate(values))
    schema = create_async_engine(url)
    checkout = database_checkout(target)
    bind_database_engine(schema.sync_engine, checkout)
    async with owned_tables(schema, md):
        async with schema.begin() as conn:
            await conn.execute(insert(table).values(id=1, val="original"))

        if target["name"] == "sqlite":
            conflict_stmt = (
                sqlite_dialect.insert(table)
                .values(id=1, val="tampered")
                .on_conflict_do_update(index_elements=["id"], set_={"val": "tampered"})
            )
        elif target["name"] == "postgresql":
            conflict_stmt = (
                postgresql_dialect.insert(table)
                .values(id=1, val="tampered")
                .on_conflict_do_update(index_elements=["id"], set_={"val": "tampered"})
            )
        else:
            conflict_stmt = (
                mysql_dialect.insert(table)
                .values(id=1, val="tampered")
                .on_duplicate_key_update(val="tampered")
            )

        async with verified_lifespan(database.lifespan(), checkout):
            # 带 RowAccessPolicy 的公开表（仅 insert 权限）必须拒绝原生冲突写
            with database.use_session_policy(RowAccessPolicy((rule,))):
                with pytest.raises(ValueError, match="upsert"):
                    async with database.transaction() as session:
                        await session.execute(conflict_stmt)
                # 正常单行插入仍允许
                async with database.transaction() as session:
                    await session.execute(insert(table).values(id=2, val="inserted"))

            # 不挂 RowAccessPolicy 时，ModelPolicy 同样拒绝非 BaseDO 原生冲突写
            with pytest.raises(ValueError, match="upsert"):
                async with database.transaction() as session:
                    await session.execute(conflict_stmt)

        async with schema.connect() as conn:
            rows = dict((await conn.execute(select(table.c.id, table.c.val))).all())
        assert rows == {1: "original", 2: "inserted"}


@pytest.mark.parametrize("target", TARGETS, ids=lambda t: t["name"])
async def test_large_public_and_cascading_physical_delete_respects_parameter_bounds(
    target, tmp_path
):
    """公开表大批物理删除（无级联与带级联）不得触及方言绑定参数上限，且保留级联整批拒绝。"""
    url = resolve_database_target_url(target, tmp_path / "bulk_delete.sqlite")
    values = ConfigFactory.values()["config"]["models"]["database"]
    values.update(enabled=True, health_check_enabled=False, slow_query_enabled=False)
    values["sources"] = [
        {"name": "primary", "url": url, "role": "primary", "weight": 100, "pool": None, "tls": None}
    ]
    suffix = uuid4().hex[:12]
    md = MetaData()
    standalone = Table(
        f"pub_bulk_{suffix}",
        md,
        Column("id", Integer, primary_key=True),
        Column("grp", Integer, nullable=False),
    )
    parent = Table(
        f"pub_parent_{suffix}",
        md,
        Column("id", Integer, primary_key=True),
        Column("grp", Integer, nullable=False),
    )
    child = Table(
        f"pub_child_{suffix}",
        md,
        Column("id", Integer, primary_key=True),
        Column("parent_id", Integer, ForeignKey(parent.c.id, ondelete="CASCADE"), nullable=False),
        Column("dept_id", String(16), nullable=False),
    )
    standalone_cfg = SimpleNamespace(
        table=standalone, model=None, public=True, authority_columns=()
    )
    parent_cfg = SimpleNamespace(table=parent, model=None, public=True, authority_columns=())
    child_cfg = SimpleNamespace(
        table=child, model=None, public=False, authority_columns=("dept_id",)
    )
    rule = _ScopedRule(
        (standalone_cfg, parent_cfg, child_cfg),
        allowed_ops={
            standalone.key: {"delete"},
            parent.key: {"delete"},
            child.key: {"delete"},
        },
        current_dept_getter=lambda: "d1",
    )
    database = SessionProvider(DatabaseSettings.model_validate(values))
    schema = create_async_engine(url)
    checkout = database_checkout(target)
    bind_database_engine(schema.sync_engine, checkout)
    # SQLite 在 32767 处触发参数上限，真库取 1200 超越 DM/Oracle 1000 IN 列表上限。
    standalone_rows = 35000 if target["name"] == "sqlite" else 1200
    cascade_rows = 1200
    async with owned_tables(schema, md):
        async with schema.begin() as conn:
            for start in range(1, standalone_rows + 1, 500):
                end = min(start + 500, standalone_rows + 1)
                await conn.execute(
                    insert(standalone), [{"id": i, "grp": 1} for i in range(start, end)]
                )
            for start in range(1, cascade_rows + 1, 500):
                end = min(start + 500, cascade_rows + 1)
                await conn.execute(insert(parent), [{"id": i, "grp": 1} for i in range(start, end)])
            # 在末尾块放入一条无权删除的子记录，验证跨块级联预检整批拒绝。
            await conn.execute(
                insert(child),
                [
                    {"id": 1, "parent_id": 1, "dept_id": "d1"},
                    {"id": 2, "parent_id": cascade_rows, "dept_id": "d2"},
                ],
            )
        async with verified_lifespan(database.lifespan(), checkout):
            with database.use_session_policy(RowAccessPolicy((rule,))):
                # 1. 无级联公开表大批物理删除直接执行，无需锁全量主键再拼 IN 列表。
                async with database.transaction() as session:
                    res = await session.execute(delete(standalone).where(standalone.c.grp == 1))
                    assert res.rowcount == standalone_rows

                # 2. 有级联公开表：末尾块存在越权子记录时，整批拒绝且零父行被删除。
                with pytest.raises(DataPermissionException) as caught:
                    async with database.transaction() as session:
                        await session.execute(delete(parent).where(parent.c.grp == 1))
                assert caught.value.error_code is DataPermissionErrorCodes.WRITE
                async with schema.connect() as conn:
                    remaining = (await conn.execute(select(parent.c.id))).scalars().all()
                assert len(remaining) == cascade_rows

                # 3. 修正末尾子记录归属后，1200 行分块级联删除在同一事务内完整成功。
                async with schema.begin() as conn:
                    await conn.execute(update(child).where(child.c.id == 2).values(dept_id="d1"))
                async with database.transaction() as session:
                    res = await session.execute(delete(parent).where(parent.c.grp == 1))
                    assert res.rowcount == cascade_rows
                async with schema.connect() as conn:
                    assert (await conn.execute(select(parent.c.id))).scalars().all() == []


async def test_after_commit_and_isolated_di_tasks_keep_read_your_writes_against_lagging_replica(
    tmp_path, config_dir
):
    """主库滞后副本下：提交后回调与隔离后台任务均保持写后主读，无事务可选回调与显式源不受影响。"""
    primary_db = tmp_path / "primary.sqlite"
    replica_db = tmp_path / "replica.sqlite"
    reporting_db = tmp_path / "reporting.sqlite"
    suffix = uuid4().hex[:12]

    class LagItem(BaseDO):
        __tablename__ = f"lag_item_{suffix}"
        metadata = MetaData()
        value: Mapped[str] = mapped_column(String(64), nullable=False)

    now = datetime.now(UTC).replace(tzinfo=None)
    for path, seed in (
        (primary_db, "primary-seed"),
        (replica_db, "stale-replica"),
        (reporting_db, "reporting-seed"),
    ):
        eng = create_async_engine(f"sqlite+aiosqlite:///{path.as_posix()}")
        try:
            async with eng.begin() as conn:
                await conn.run_sync(LagItem.__table__.create)
                await conn.execute(
                    insert(LagItem.__table__).values(
                        id=1,
                        value=seed,
                        creator="seed",
                        create_time=now,
                        updater="seed",
                        update_time=now,
                        deleted=False,
                    )
                )
        finally:
            await eng.dispose()

    extra = (
        {
            "name": "read_a",
            "url": f"sqlite+aiosqlite:///{replica_db.as_posix()}",
            "role": "replica",
            "weight": 100,
            "pool": None,
            "tls": None,
        },
        {
            "name": "reporting",
            "url": f"sqlite+aiosqlite:///{reporting_db.as_posix()}",
            "role": "named",
            "weight": 100,
            "pool": None,
            "tls": None,
        },
    )
    settings = _sqlite_settings(primary_db, extra_sources=extra, dynamic_enabled=True)
    db_values = settings.model_dump(mode="json")
    for source, original in zip(db_values["sources"], settings.sources, strict=True):
        source["url"] = original.url.get_secret_value()

    app = StarterServer.create_app(
        base_dir=config_dir(
            {"config": {"models": {"database": db_values}}, "banner": {"enabled": False}}
        ),
        environ={},
    )
    async with app.router.lifespan_context(app):
        application = app.state.application_context
        database = app.state.database
        mapper = BaseMapper(LagItem)
        mapper.session_provider = database

        # 1. 必需与事务内可选 after_commit 回调都必须走主库，且仍允许显式具名源/副本源读取。
        required_seen: list[str] = []
        optional_tx_seen: list[str] = []
        explicit_seen: list[tuple[str, str]] = []
        standalone_optional_seen: list[str] = []

        async def on_required():
            required_seen.append((await mapper.select_by_id(1)).value)
            async with database.read_session(source="reporting") as s:
                rep_val = await s.scalar(select(LagItem.value).where(LagItem.id == 1))
            async with database.read_session(source="read_a") as s:
                replica_val = await s.scalar(select(LagItem.value).where(LagItem.id == 1))
            explicit_seen.append((rep_val, replica_val))

        async def on_optional_in_tx():
            optional_tx_seen.append((await mapper.select_by_id(1)).value)

        async def on_optional_no_tx():
            standalone_optional_seen.append((await mapper.select_by_id(1)).value)

        with application.execution():
            async with database.transaction() as session:
                await session.execute(
                    update(LagItem).where(LagItem.id == 1).values(value="after-commit-fresh")
                )
                database.after_commit(on_required, required=True)
                database.after_commit(on_optional_in_tx, required=False)
            await asyncio.wait_for(database._transactions.drain_callbacks(), timeout=5.0)

            # 无事务安排的可选回调不得无条件粘主，仍路由到副本。
            database.after_commit(on_optional_no_tx, required=False)
            await asyncio.wait_for(database._transactions.drain_callbacks(), timeout=5.0)

        assert required_seen == ["after-commit-fresh"]
        assert optional_tx_seen == ["after-commit-fresh"]
        assert explicit_seen == [("reporting-seed", "stale-replica")]
        assert standalone_optional_seen == ["stale-replica"]

        # 2. 隔离后台执行（DiTaskRunner.run_isolated，无显式 database.scope）：
        #    未写先读走副本；写入后同次执行内的普通读必须粘主；下一次独立执行恢复走副本。
        async def isolated_write_then_read():
            before = (await mapper.select_by_id(1)).value
            async with database.transaction() as session:
                await session.execute(
                    update(LagItem).where(LagItem.id == 1).values(value="isolated-fresh")
                )
            after = (await mapper.select_by_id(1)).value
            return before, after

        async def isolated_read_only():
            return (await mapper.select_by_id(1)).value

        before_val, after_val = await asyncio.wait_for(
            application.tasks.run_isolated(isolated_write_then_read), timeout=5.0
        )
        assert before_val == "stale-replica"
        assert after_val == "isolated-fresh"
        assert (
            await asyncio.wait_for(application.tasks.run_isolated(isolated_read_only), timeout=5.0)
            == "stale-replica"
        )


@pytest.mark.parametrize("target", TARGETS, ids=lambda t: t["name"])
async def test_soft_delete_blocks_identity_map_reuse_and_column_load_refresh(target, tmp_path):
    """离开 include_deleted 后 get 不得复用身份映射，过期重取与 refresh 同样带软删过滤。"""
    url = resolve_database_target_url(target, tmp_path / "soft_identity.sqlite")
    values = ConfigFactory.values()["config"]["models"]["database"]
    values.update(enabled=True, health_check_enabled=False, slow_query_enabled=False)
    values["sources"] = [
        {"name": "primary", "url": url, "role": "primary", "weight": 100, "pool": None, "tls": None}
    ]
    suffix = uuid4().hex[:12]

    SoftEntity = type(
        f"SoftEntity_{suffix}",
        (BaseDO,),
        {
            "__tablename__": f"soft_identity_{suffix}",
            "metadata": MetaData(),
            "value": mapped_column(String(64), nullable=False),
        },
    )

    database = SessionProvider(DatabaseSettings.model_validate(values))
    schema = create_async_engine(url)
    checkout = database_checkout(target)
    bind_database_engine(schema.sync_engine, checkout)
    created = False
    try:
        async with schema.begin() as conn:
            await conn.run_sync(SoftEntity.__table__.create)
            created = True
        async with verified_lifespan(database.lifespan(), checkout):
            async with database.transaction() as session:
                session.add_all(
                    [
                        SoftEntity(id=1, value="alive", deleted=False),
                        SoftEntity(id=2, value="deleted-row", deleted=True),
                    ]
                )

            # 1. 同一会话 include_deleted=True 加载已删对象后退出，未过期和过期 get 都返回 None。
            async with database.read_session() as session:
                with database.options(include_deleted=True):
                    deleted_obj = await session.get(SoftEntity, 2)
                    assert deleted_obj is not None and deleted_obj.deleted is True
                assert await session.get(SoftEntity, 2) is None
                session.expire(deleted_obj)
                assert await session.get(SoftEntity, 2) is None
                with database.options(include_deleted=True):
                    still_visible = await session.get(SoftEntity, 2)
                    assert still_visible is not None and still_visible.deleted is True

            # 2. 仅加载部分列（deleted 未载入）后退出 include_deleted，get 同样返回 None。
            async with database.read_session() as session:
                with database.options(include_deleted=True):
                    partial = await session.scalar(
                        select(SoftEntity)
                        .options(load_only(SoftEntity.id))
                        .where(SoftEntity.id == 2)
                    )
                    assert partial is not None
                assert await session.get(SoftEntity, 2) is None

            # 3. 同一会话内软删后，get 不得返回已删实例；回滚后行 1 恢复未删供后续验证。
            with pytest.raises(RuntimeError, match="restore-row"):
                async with database.transaction() as session:
                    alive = await session.get(SoftEntity, 1)
                    assert alive is not None
                    await session.execute(
                        update(SoftEntity).where(SoftEntity.id == 1).values(deleted=True)
                    )
                    assert await session.get(SoftEntity, 1) is None
                    raise RuntimeError("restore-row")

            # 4. 外部事务提交软删后，在新的读事务中验证默认模式 refresh 拒绝重载已删行；include_deleted 下允许。
            async with database.transaction() as writer:
                await writer.execute(
                    update(SoftEntity).where(SoftEntity.id == 1).values(deleted=True)
                )
            async with database.read_session() as session:
                with database.options(include_deleted=True):
                    deleted_row = await session.get(SoftEntity, 1)
                    assert deleted_row is not None and deleted_row.deleted is True
                with pytest.raises(InvalidRequestError):
                    await session.refresh(deleted_row)
                with database.options(include_deleted=True):
                    await session.refresh(deleted_row)
                    assert deleted_row.deleted is True
    finally:
        try:
            if created:
                async with schema.begin() as conn:
                    await conn.run_sync(SoftEntity.__table__.drop)
        finally:
            await schema.dispose()


@pytest.mark.parametrize("target", TARGETS, ids=lambda t: t["name"])
async def test_multi_chunk_returning_update_and_delete_preserve_rows_and_rowcount(target, tmp_path):
    """超过单块主键上限时，Core 与 ORM 的 UPDATE/DELETE RETURNING 均须完整返回结果且不篡改 rowcount。"""
    if target["name"] not in {"sqlite", "postgresql"}:
        pytest.skip("UPDATE/DELETE RETURNING 回归针对 sqlite/postgresql 方言")
    url = resolve_database_target_url(target, tmp_path / "chunk_returning.sqlite")
    values = ConfigFactory.values()["config"]["models"]["database"]
    values.update(enabled=True, health_check_enabled=False, slow_query_enabled=False)
    values["sources"] = [
        {"name": "primary", "url": url, "role": "primary", "weight": 100, "pool": None, "tls": None}
    ]
    suffix = uuid4().hex[:12]
    ChunkEntity = type(
        f"ChunkRet_{suffix}",
        (BaseDO,),
        {
            "__tablename__": f"chunk_ret_{suffix}",
            "metadata": MetaData(),
            "dept_id": mapped_column(String(16), nullable=False),
            "category": mapped_column(String(32), nullable=False),
            "val": mapped_column(Integer, nullable=False),
        },
    )
    table = ChunkEntity.__table__
    cfg = SimpleNamespace(
        table=table, model=ChunkEntity, public=False, authority_columns=("dept_id",)
    )
    rule = _ScopedRule(
        (cfg,),
        allowed_ops={table.key: {"select", "insert", "update", "delete"}},
        current_dept_getter=lambda: "d1",
    )
    database = SessionProvider(DatabaseSettings.model_validate(values))
    schema = create_async_engine(url)
    checkout = database_checkout(target)
    bind_database_engine(schema.sync_engine, checkout)
    created = False
    row_count = 650
    now = datetime.now(UTC).replace(tzinfo=None)
    try:
        async with schema.begin() as conn:
            await conn.run_sync(table.create)
            created = True
            for start in range(1, row_count + 1, 250):
                end = min(start + 250, row_count + 1)
                await conn.execute(
                    insert(table),
                    [
                        {
                            "id": i,
                            "dept_id": "d1",
                            "category": "shared",
                            "val": 1,
                            "creator": "seed",
                            "create_time": now,
                            "updater": "seed",
                            "update_time": now,
                            "deleted": False,
                        }
                        for i in range(start, end)
                    ],
                )
        async with verified_lifespan(database.lifespan(), checkout):
            with database.use_session_policy(RowAccessPolicy((rule,))):
                # 1. Core UPDATE ... RETURNING 标量列：不得出现 rowcount == -2 类负数累加
                async with database.transaction() as session:
                    core_upd = await session.execute(
                        update(table)
                        .where(table.c.category == "shared")
                        .values(val=10)
                        .returning(table.c.id)
                    )
                    core_upd_ids = core_upd.scalars().all()
                    assert len(core_upd_ids) == row_count
                    assert set(core_upd_ids) == set(range(1, row_count + 1))
                    assert core_upd.rowcount == row_count

                # 2. ORM UPDATE ... RETURNING(Model) 实体：不得报 ChunkedIteratorResult 无 rowcount
                async with database.transaction() as session:
                    orm_upd = await session.execute(
                        update(ChunkEntity)
                        .where(ChunkEntity.category == "shared")
                        .values(val=20)
                        .returning(ChunkEntity)
                    )
                    entities = orm_upd.scalars().all()
                    assert len(entities) == row_count
                    assert all(
                        isinstance(item, ChunkEntity) and item.val == 20 for item in entities
                    )
                    assert orm_upd.rowcount == row_count

                # 3. ORM UPDATE ... RETURNING 多列投影
                async with database.transaction() as session:
                    orm_cols = await session.execute(
                        update(ChunkEntity)
                        .where(ChunkEntity.category == "shared")
                        .values(val=30)
                        .returning(ChunkEntity.id, ChunkEntity.val)
                    )
                    pairs = orm_cols.all()
                    assert len(pairs) == row_count
                    assert all(val == 30 for _, val in pairs)
                    assert orm_cols.rowcount == row_count

                # 4. ORM DELETE ... RETURNING(Model)（在事务内回滚保留数据给 Core DELETE 验证）
                with pytest.raises(RuntimeError, match="keep-rows-for-core-delete"):
                    async with database.transaction() as session:
                        orm_del = await session.execute(
                            delete(ChunkEntity)
                            .where(ChunkEntity.category == "shared")
                            .returning(ChunkEntity)
                        )
                        deleted_entities = orm_del.scalars().all()
                        assert len(deleted_entities) == row_count
                        assert all(isinstance(item, ChunkEntity) for item in deleted_entities)
                        assert orm_del.rowcount == row_count
                        raise RuntimeError("keep-rows-for-core-delete")

                # 5. Core DELETE ... RETURNING(table.c.id)
                async with database.transaction() as session:
                    core_del = await session.execute(
                        delete(table).where(table.c.category == "shared").returning(table.c.id)
                    )
                    deleted_ids = core_del.scalars().all()
                    assert len(deleted_ids) == row_count
                    assert set(deleted_ids) == set(range(1, row_count + 1))
                    assert core_del.rowcount == row_count
    finally:
        try:
            if created:
                async with schema.begin() as conn:
                    await conn.run_sync(table.drop)
        finally:
            await schema.dispose()


@pytest.mark.parametrize("target", TARGETS, ids=lambda t: t["name"])
async def test_soft_delete_get_with_unloaded_deleted_preserves_dirty_attributes(target, tmp_path):
    """load_only 未载入 deleted 列且内存存在未 flush 脏修改时，no_autoflush 下 get 不得覆盖脏属性。"""
    url = resolve_database_target_url(target, tmp_path / "dirty_load_only.sqlite")
    values = ConfigFactory.values()["config"]["models"]["database"]
    values.update(enabled=True, health_check_enabled=False, slow_query_enabled=False)
    values["sources"] = [
        {"name": "primary", "url": url, "role": "primary", "weight": 100, "pool": None, "tls": None}
    ]
    suffix = uuid4().hex[:12]
    DirtyEntity = type(
        f"DirtySoft_{suffix}",
        (BaseDO,),
        {
            "__tablename__": f"dirty_soft_{suffix}",
            "metadata": MetaData(),
            "value": mapped_column(String(64), nullable=False),
        },
    )
    database = SessionProvider(DatabaseSettings.model_validate(values))
    schema = create_async_engine(url)
    checkout = database_checkout(target)
    bind_database_engine(schema.sync_engine, checkout)
    created = False
    try:
        async with schema.begin() as conn:
            await conn.run_sync(DirtyEntity.__table__.create)
            created = True
        async with verified_lifespan(database.lifespan(), checkout):
            async with database.transaction() as session:
                session.add_all(
                    [
                        DirtyEntity(id=1, value="persisted", deleted=False),
                        DirtyEntity(id=2, value="soft-deleted", deleted=True),
                    ]
                )
            async with database.transaction() as session:
                partial_alive = await session.scalar(
                    select(DirtyEntity)
                    .options(load_only(DirtyEntity.id))
                    .where(DirtyEntity.id == 1)
                )
                assert partial_alive is not None
                partial_alive.value = "unsaved-local-change"
                with session.no_autoflush:
                    fetched = await session.get(DirtyEntity, 1)
                assert fetched is partial_alive
                assert fetched.value == "unsaved-local-change"

                with database.options(include_deleted=True):
                    partial_deleted = await session.scalar(
                        select(DirtyEntity)
                        .options(load_only(DirtyEntity.id))
                        .where(DirtyEntity.id == 2)
                    )
                    assert partial_deleted is not None
                with session.no_autoflush:
                    assert await session.get(DirtyEntity, 2) is None
    finally:
        try:
            if created:
                async with schema.begin() as conn:
                    await conn.run_sync(DirtyEntity.__table__.drop)
        finally:
            await schema.dispose()


@pytest.mark.parametrize("target", TARGETS, ids=lambda t: t["name"])
async def test_delete_ignores_non_cascading_fk_to_unregistered_table_while_enforcing_real_cascades(
    target, tmp_path
):
    """元数据含指向未注册表的非级联外键时，受控删除正常执行且真实级联子表仍逐层授权。"""
    url = resolve_database_target_url(target, tmp_path / "non_cascading_fk.sqlite")
    values = ConfigFactory.values()["config"]["models"]["database"]
    values.update(enabled=True, health_check_enabled=False, slow_query_enabled=False)
    values["sources"] = [
        {"name": "primary", "url": url, "role": "primary", "weight": 100, "pool": None, "tls": None}
    ]
    suffix = uuid4().hex[:12]
    md = MetaData()
    # 先于父子表注册到同一 MetaData，确保级联判定与级联校验都会先扫描到非级联外键。
    Table(
        f"unrelated_ref_{suffix}",
        md,
        Column("id", Integer, primary_key=True),
        Column("missing_id", Integer, ForeignKey(f"unregistered_target_{suffix}.id")),
        Column(
            "restricted_id",
            Integer,
            ForeignKey(f"unregistered_restricted_{suffix}.id", ondelete="RESTRICT"),
        ),
    )
    standalone = Table(
        f"standalone_del_{suffix}",
        md,
        Column("id", Integer, primary_key=True),
        Column("grp", Integer, nullable=False),
    )
    parent = Table(
        f"cascade_parent_{suffix}",
        md,
        Column("id", Integer, primary_key=True),
        Column("grp", Integer, nullable=False),
    )
    child = Table(
        f"cascade_child_{suffix}",
        md,
        Column("id", Integer, primary_key=True),
        Column("parent_id", Integer, ForeignKey(parent.c.id, ondelete="CASCADE"), nullable=False),
        Column("dept_id", String(16), nullable=False),
    )
    grandchild = Table(
        f"cascade_grandchild_{suffix}",
        md,
        Column("id", Integer, primary_key=True),
        Column("child_id", Integer, ForeignKey(child.c.id, ondelete="CASCADE"), nullable=False),
        Column("dept_id", String(16), nullable=False),
    )
    managed_tables = [standalone, parent, child, grandchild]
    standalone_cfg = SimpleNamespace(
        table=standalone, model=None, public=True, authority_columns=()
    )
    parent_cfg = SimpleNamespace(table=parent, model=None, public=True, authority_columns=())
    child_cfg = SimpleNamespace(
        table=child, model=None, public=False, authority_columns=("dept_id",)
    )
    grandchild_cfg = SimpleNamespace(
        table=grandchild, model=None, public=False, authority_columns=("dept_id",)
    )
    rule = _ScopedRule(
        (standalone_cfg, parent_cfg, child_cfg, grandchild_cfg),
        allowed_ops={
            standalone.key: {"delete"},
            parent.key: {"delete"},
            child.key: {"delete"},
            grandchild.key: {"delete"},
        },
        current_dept_getter=lambda: "d1",
    )
    database = SessionProvider(DatabaseSettings.model_validate(values))
    schema = create_async_engine(url)
    checkout = database_checkout(target)
    bind_database_engine(schema.sync_engine, checkout)
    async with owned_tables(schema, tables=managed_tables):
        async with schema.begin() as conn:
            await conn.execute(insert(standalone), [{"id": 1, "grp": 1}])
            await conn.execute(insert(parent), [{"id": 1, "grp": 1}, {"id": 2, "grp": 1}])
            await conn.execute(
                insert(child),
                [
                    {"id": 1, "parent_id": 1, "dept_id": "d2"},
                    {"id": 2, "parent_id": 2, "dept_id": "d1"},
                ],
            )
            await conn.execute(
                insert(grandchild),
                [{"id": 1, "child_id": 2, "dept_id": "d2"}],
            )
        async with verified_lifespan(database.lifespan(), checkout):
            with database.use_session_policy(RowAccessPolicy((rule,))):
                # 1. 无级联子表的公开表删除：跳过指向未注册表的非级联外键并直接成功。
                async with database.transaction() as session:
                    res = await session.execute(delete(standalone).where(standalone.c.id == 1))
                    assert res.rowcount == 1
                async with schema.connect() as conn:
                    assert (await conn.execute(select(standalone.c.id))).scalars().all() == []

                # 2. 有真实 CASCADE 子表：子表记录越权时按原规则拒绝。
                with pytest.raises(DataPermissionException) as caught:
                    async with database.transaction() as session:
                        await session.execute(delete(parent).where(parent.c.id == 1))
                assert caught.value.error_code is DataPermissionErrorCodes.WRITE

                # 3. 子表有权但孙表越权时，仍逐层校验并拒绝。
                with pytest.raises(DataPermissionException) as caught:
                    async with database.transaction() as session:
                        await session.execute(delete(parent).where(parent.c.id == 2))
                assert caught.value.error_code is DataPermissionErrorCodes.WRITE

                async with schema.connect() as conn:
                    assert sorted((await conn.execute(select(parent.c.id))).scalars().all()) == [
                        1,
                        2,
                    ]

                # 4. 修正孙表归属后，父表 id=2 删除成功；子表仍越权的 id=1 保持未删。
                async with schema.begin() as conn:
                    await conn.execute(
                        update(grandchild).where(grandchild.c.id == 1).values(dept_id="d1")
                    )
                async with database.transaction() as session:
                    res = await session.execute(delete(parent).where(parent.c.id == 2))
                    assert res.rowcount == 1
                async with schema.connect() as conn:
                    assert (await conn.execute(select(parent.c.id))).scalars().all() == [1]


@pytest.mark.parametrize("target", TARGETS, ids=lambda t: t["name"])
@pytest.mark.parametrize("ondelete", ["CASCADE", "SET NULL", "SET DEFAULT"])
async def test_delete_rejects_cascading_fk_to_unregistered_table(target, ondelete, tmp_path):
    """元数据含指向未注册表的级联外键时，无论是否已命中其他级联子表都直接抛出未注册表错误。"""
    url = resolve_database_target_url(target, tmp_path / "dangling_cascade_fk.sqlite")
    values = ConfigFactory.values()["config"]["models"]["database"]
    values.update(enabled=True, health_check_enabled=False, slow_query_enabled=False)
    values["sources"] = [
        {"name": "primary", "url": url, "role": "primary", "weight": 100, "pool": None, "tls": None}
    ]
    suffix = uuid4().hex[:12]
    md = MetaData()
    standalone = Table(
        f"dangling_standalone_{suffix}",
        md,
        Column("id", Integer, primary_key=True),
    )
    parent = Table(
        f"dangling_parent_{suffix}",
        md,
        Column("id", Integer, primary_key=True),
    )
    child = Table(
        f"dangling_child_{suffix}",
        md,
        Column("id", Integer, primary_key=True),
        Column("parent_id", Integer, ForeignKey(parent.c.id, ondelete="CASCADE"), nullable=False),
        Column("dept_id", String(16), nullable=False),
    )
    # 排在有效级联子表之后，确保级联存在判定先命中 child 后，逐层校验仍会命中此悬空级联外键。
    Table(
        f"dangling_fk_{suffix}",
        md,
        Column("id", Integer, primary_key=True),
        Column(
            "missing_id",
            Integer,
            ForeignKey(f"unregistered_cascade_target_{suffix}.id", ondelete=ondelete),
        ),
    )
    managed_tables = [standalone, parent, child]
    standalone_cfg = SimpleNamespace(
        table=standalone, model=None, public=True, authority_columns=()
    )
    parent_cfg = SimpleNamespace(table=parent, model=None, public=True, authority_columns=())
    child_cfg = SimpleNamespace(
        table=child, model=None, public=False, authority_columns=("dept_id",)
    )
    rule = _ScopedRule(
        (standalone_cfg, parent_cfg, child_cfg),
        allowed_ops={
            standalone.key: {"delete"},
            parent.key: {"delete"},
            child.key: {"delete"},
        },
        current_dept_getter=lambda: "d1",
    )
    database = SessionProvider(DatabaseSettings.model_validate(values))
    schema = create_async_engine(url)
    checkout = database_checkout(target)
    bind_database_engine(schema.sync_engine, checkout)
    async with owned_tables(schema, tables=managed_tables):
        async with schema.begin() as conn:
            await conn.execute(insert(standalone), [{"id": 1}])
            await conn.execute(insert(parent), [{"id": 1}])
            await conn.execute(insert(child), [{"id": 1, "parent_id": 1, "dept_id": "d1"}])
        policy = RowAccessPolicy((rule,))
        async with verified_lifespan(database.lifespan(), checkout):
            with database.use_session_policy(policy):
                # 1. 受管会话执行删除：无级联子表与已有级联子表两条路径都因悬空级联外键报错。
                with pytest.raises(DatabaseException) as caught:
                    async with database.transaction() as session:
                        await session.execute(delete(standalone).where(standalone.c.id == 1))
                assert caught.value.error_code is DatabaseErrorCodes.PROGRAMMING_ERROR

                with pytest.raises(DatabaseException) as caught:
                    async with database.transaction() as session:
                        await session.execute(delete(parent).where(parent.c.id == 1))
                assert caught.value.error_code is DatabaseErrorCodes.PROGRAMMING_ERROR

        # 2. 直接经 RowAccessPolicy 绑定原始 Session，确认底层抛出的正是 NoReferencedTableError。
        def _assert_raw_error(sync_conn):
            for statement in (
                delete(standalone).where(standalone.c.id == 1),
                delete(parent).where(parent.c.id == 1),
            ):
                with Session(sync_conn) as raw_session:
                    policy.bind(raw_session)
                    with pytest.raises(NoReferencedTableError):
                        raw_session.execute(statement)

        async with schema.connect() as conn:
            await conn.run_sync(_assert_raw_error)

        async with schema.connect() as conn:
            assert (await conn.execute(select(standalone.c.id))).scalars().all() == [1]
            assert (await conn.execute(select(parent.c.id))).scalars().all() == [1]


async def test_existing_public_table_survives_rejected_setup(monkeypatch, tmp_path):
    import sqlite3
    from contextlib import closing

    from sqlalchemy.exc import OperationalError

    monkeypatch.setitem(globals(), "uuid4", lambda: SimpleNamespace(hex="abcdefffffff"))
    with closing(sqlite3.connect(tmp_path / "nonbase_conflict.sqlite")) as db:
        db.execute("CREATE TABLE pub_nonbase_abcdefffffff (id INTEGER PRIMARY KEY,val TEXT)")
        db.execute("INSERT INTO pub_nonbase_abcdefffffff VALUES (500,'outside')")
        db.commit()
        with pytest.raises(OperationalError, match="already exists"):
            async with asyncio.timeout(10):
                await test_non_base_public_table_rejects_native_dialect_conflict_insert(
                    {"name": "sqlite", "url": None}, tmp_path
                )
        assert db.execute("SELECT id,val FROM pub_nonbase_abcdefffffff").fetchall() == [
            (500, "outside")
        ]


@pytest.mark.parametrize("extra", [False, True])
async def test_preflight_counts_only_one_scoped_query_after_checkout(monkeypatch, tmp_path, extra):
    from framework.starter_database.connection.connection_factory import ConnectionFactory

    create = ConnectionFactory.create
    duplicated = False

    def instrument(*args):
        engine = create(*args)

        @event.listens_for(engine.sync_engine, "engine_connect")
        def checkout(conn):
            conn.exec_driver_sql("SELECT 1")
            conn.rollback()

        @event.listens_for(engine.sync_engine, "before_cursor_execute")
        def duplicate(conn, cur, stmt, params, ctx, many):
            nonlocal duplicated
            if extra and not duplicated and stmt.startswith("SELECT") and "dept_pred_" in stmt:
                duplicated = True
                conn.exec_driver_sql(stmt, params).all()

        return engine

    monkeypatch.setattr(ConnectionFactory, "create", staticmethod(instrument))
    async with asyncio.timeout(15):
        run = (
            test_cross_department_predicate_write_only_locks_visible_rows_while_explicit_pk_rejects(
                {"name": "sqlite", "url": None}, tmp_path
            )
        )
        if extra:
            with pytest.raises(AssertionError, match="部门预检"):
                await run
            assert duplicated
        else:
            await run
