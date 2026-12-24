from datetime import UTC, datetime
from uuid import uuid4

import pytest
from sqlalchemy import (
    Column,
    DateTime,
    Integer,
    MetaData,
    String,
    Table,
    insert,
    literal,
    select,
    update,
)
from sqlalchemy.orm.attributes import flag_modified

from framework.starter_data_permission.core.data_permission_policy import DataPermissionPolicy
from framework.starter_data_permission.core.data_permission_registry import DataPermissionRegistry
from framework.starter_data_permission.model.data_permission_model import DataPermissionModel
from framework.starter_database.query.row_access_policy import RowAccessPolicy
from framework.starter_database.session.session_provider import SessionProvider


@pytest.mark.parametrize(
    ("field", "forged"),
    [
        ("creator", "forged-actor"),
        ("create_time", datetime(2000, 1, 1)),
    ],
)
async def test_orm_flush_and_core_update_both_reject_creation_audit_mutations(
    database_case, field, forged
):
    database, Item, mapper = database_case
    with database.scope(account_id="origin-actor"):
        original = await mapper.insert(Item(value="initial"))
    baseline = await mapper.select_by_id(original.id)
    assert baseline is not None

    # Core UPDATE 拒绝通过 values / ordered_values / 参数改写创建审计字段。
    with database.scope(account_id="editor-actor"):
        with pytest.raises(ValueError, match="审计字段"):
            await mapper.write(update(Item).where(Item.id == original.id).values({field: forged}))
        with pytest.raises(ValueError, match="审计字段"):
            await mapper.write(
                update(Item).where(Item.id == original.id).ordered_values((field, forged))
            )
        with pytest.raises(ValueError, match="审计字段"):
            async with database.transaction() as session:
                await session.execute(
                    update(Item).where(Item.id == original.id),
                    {field: forged},
                )

    # 受管 ORM 显式 flush 拒绝修改持久实体的创建审计字段。
    with database.scope(account_id="editor-actor"):
        with pytest.raises(ValueError, match="创建审计字段"):
            async with database.transaction() as session:
                loaded = await session.get(Item, original.id)
                loaded.value = "mutated-with-forged-audit"
                setattr(loaded, field, forged)
                await session.flush()

    # 事务退出时的隐式 flush 同样拒绝修改创建审计字段，且整笔事务回滚。
    with database.scope(account_id="editor-actor"):
        with pytest.raises(ValueError, match="创建审计字段"):
            async with database.transaction() as session:
                loaded = await session.get(Item, original.id)
                loaded.value = "implicit-flush-mutated"
                setattr(loaded, field, forged)

    saved = await mapper.select_by_id(original.id)
    assert saved is not None
    assert saved.value == "initial"
    assert saved.creator == "origin-actor"
    assert saved.create_time == baseline.create_time


async def test_orm_flush_rejects_creation_audit_mutation_via_expression_expired_merge_and_flag(
    database_case,
):
    database, Item, mapper = database_case
    with database.scope(account_id="origin-actor"):
        original = await mapper.insert(Item(value="baseline"))
    baseline = await mapper.select_by_id(original.id)
    assert baseline is not None

    # SQL 表达式赋值创建字段同样被拒。
    with pytest.raises(ValueError, match="创建审计字段"):
        async with database.transaction() as session:
            loaded = await session.get(Item, original.id)
            loaded.creator = literal("sql-forged")
            await session.flush()

    # 过期属性未加载直接赋值创建字段同样被拒。
    with pytest.raises(ValueError, match="创建审计字段"):
        async with database.transaction() as session:
            loaded = await session.get(Item, original.id)
            session.expire(loaded, ["creator"])
            loaded.creator = "expired-forged"
            await session.flush()

    # 显式 flag_modified 试图强制回写创建字段同样被拒。
    with pytest.raises(ValueError, match="创建审计字段"):
        async with database.transaction() as session:
            loaded = await session.get(Item, original.id)
            flag_modified(loaded, "creator")
            await session.flush()

    # merge 携带伪造创建字段同样被拒。
    with pytest.raises(ValueError, match="创建审计字段"):
        async with database.transaction() as session:
            await session.merge(Item(id=original.id, value="merged", creator="merged-forged"))
            await session.flush()

    # 同一事务先插入 flush 变为持久实体，随后再篡改创建字段同样被拒且整笔回滚。
    with database.scope(account_id="origin-actor"):
        with pytest.raises(ValueError, match="创建审计字段"):
            async with database.transaction() as session:
                created = Item(value="same-tx")
                session.add(created)
                await session.flush()
                created.creator = "tampered-same-tx"
                await session.flush()

    rows = await mapper.select_list()
    assert len(rows) == 1
    assert rows[0].id == original.id
    assert rows[0].value == "baseline"
    assert rows[0].creator == "origin-actor"
    assert rows[0].create_time == baseline.create_time


async def test_orm_flush_rejects_creation_audit_mutation_even_with_row_access_and_audit_disabled(
    database_case,
):
    database, Item, mapper = database_case
    with database.scope(account_id="origin-actor"):
        original = await mapper.insert(Item(value="initial"))
    baseline = await mapper.select_by_id(original.id)
    assert baseline is not None

    # 安装 RowAccessPolicy 且具备全部行写权限时，仍拒绝篡改创建审计字段。
    class AllowAllService:
        def execution_key(self):
            return ("authorized-editor",)

        def has_workload_context(self) -> bool:
            return False

        def authorize_action(self, table_key: str, operation: str) -> None:
            return None

    registry = DataPermissionRegistry([DataPermissionModel(Item, True, None)])
    row_policy = RowAccessPolicy((DataPermissionPolicy(registry, AllowAllService()),))
    with database.use_session_policy(row_policy):
        with database.scope(account_id="authorized-editor"):
            with pytest.raises(ValueError, match="创建审计字段"):
                async with database.transaction() as session:
                    loaded = await session.get(Item, original.id)
                    loaded.create_time = datetime(2001, 2, 3)
                    await session.flush()
            # 仅修改业务字段正常放行并更新 updater/update_time。
            async with database.transaction() as session:
                loaded = await session.get(Item, original.id)
                loaded.value = "legit-update"
                await session.flush()

    saved = await mapper.select_by_id(original.id)
    assert saved.value == "legit-update"
    assert saved.creator == "origin-actor"
    assert saved.updater == "authorized-editor"
    assert saved.create_time == baseline.create_time

    # 关闭 audit_enabled 且无登录主体时，持久实体仍不可修改创建字段，但正常业务更新和系统插入允许。
    disabled = SessionProvider(database.settings.model_copy(update={"audit_enabled": False}))
    async with disabled.lifespan():
        with pytest.raises(ValueError, match="创建审计字段"):
            async with disabled.transaction() as session:
                loaded = await session.get(Item, original.id)
                loaded.creator = "bypass-when-disabled"
                await session.flush()
        async with disabled.transaction() as session:
            loaded = await session.get(Item, original.id)
            loaded.value = "system-update"
            session.add(Item(value="system-insert", creator="system-job"))
            await session.flush()
        async with disabled.read_session() as session:
            rows = {row.value: row for row in (await session.scalars(select(Item))).all()}
            assert rows["system-update"].creator == "origin-actor"
            assert rows["system-update"].create_time == baseline.create_time
            assert rows["system-insert"].creator == "system-job"
            assert rows["system-insert"].create_time.tzinfo is None
            now_utc = datetime.now(UTC).replace(tzinfo=None)
            assert abs((now_utc - rows["system-insert"].create_time).total_seconds()) < 10


async def test_core_update_rejects_creation_audit_mutation_even_without_update_time_column(
    database_case,
):
    database, _, _ = database_case
    metadata = MetaData()
    creation_only = Table(
        f"creation_only_audit_{uuid4().hex[:12]}",
        metadata,
        Column("id", Integer, primary_key=True),
        Column("creator", String(64), nullable=False),
        Column("create_time", DateTime(timezone=False), nullable=False),
        Column("label", String(64), nullable=False),
    )
    engine = database._registry.entries["primary"].engine
    async with engine.begin() as connection:
        await connection.run_sync(creation_only.create)
    try:
        origin_time = datetime(2025, 6, 1, 12, 0, 0)
        async with database.transaction() as session:
            await session.execute(
                insert(creation_only).values(
                    id=1, creator="origin", create_time=origin_time, label="v1"
                )
            )
        for field, forged in (("creator", "forged"), ("create_time", datetime(2000, 1, 1))):
            with pytest.raises(ValueError, match="审计字段"):
                async with database.transaction() as session:
                    await session.execute(
                        update(creation_only).where(creation_only.c.id == 1).values({field: forged})
                    )
            with pytest.raises(ValueError, match="审计字段"):
                async with database.transaction() as session:
                    await session.execute(
                        update(creation_only).where(creation_only.c.id == 1),
                        {field: forged},
                    )
        async with database.transaction() as session:
            await session.execute(
                update(creation_only).where(creation_only.c.id == 1).values(label="v2")
            )
        async with database.read_session() as session:
            row = (await session.execute(select(creation_only))).one()
            assert row.creator == "origin"
            assert row.create_time == origin_time
            assert row.label == "v2"
    finally:
        async with engine.begin() as connection:
            await connection.run_sync(creation_only.drop)
