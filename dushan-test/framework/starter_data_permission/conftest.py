import os
from contextlib import asynccontextmanager
from datetime import UTC, datetime, timedelta
from uuid import uuid4

import pytest
from sqlalchemy import (
    JSON,
    Column,
    ForeignKey,
    Integer,
    MetaData,
    String,
    Table,
    UniqueConstraint,
    delete,
    insert,
    select,
    update,
)
from sqlalchemy.ext.asyncio import create_async_engine
from sqlalchemy.orm import mapped_column, relationship

from fixtures.config_factory import ConfigFactory
from fixtures.database_fixtures import (
    TARGETS,
    assert_engine_matches_target,
    bind_application_database,
    bind_database_engine,
    database_checkout,
    owned_tables,
    resolve_database_target_url,
)
from framework.starter_cache.core.cache_handler import CacheHandler
from framework.starter_data_permission.config.data_permission_settings import DataPermissionSettings
from framework.starter_data_permission.core.data_permission_policy import DataPermissionPolicy
from framework.starter_data_permission.core.data_permission_registry import DataPermissionRegistry
from framework.starter_data_permission.core.data_permission_service import DataPermissionService
from framework.starter_data_permission.decorators.data_permission import (
    data_permission,
    public_data,
)
from framework.starter_data_permission.definitions.enums.data_scope import DataScope
from framework.starter_data_permission.model.data_permission_model import DataPermissionModel
from framework.starter_data_permission.model.data_scope_rule import DataScopeRule
from framework.starter_database.model.base_do import BaseDO
from framework.starter_database.repository.base_mapper import BaseMapper
from framework.starter_security.config.security_settings import SecuritySettings
from framework.starter_security.context.security_context import SecurityContext
from framework.starter_security.core.opaque_token import OpaqueToken
from framework.starter_security.core.security_service import SecurityService
from framework.starter_security.definitions.enums.security_realm import SecurityRealm
from framework.starter_security.model.login_session import LoginSession
from framework.starter_security.model.permission_snapshot import PermissionSnapshot
from framework.starter_web.routing.route_policy import RoutePolicy
from server.starter_server import StarterServer


class Tokens:
    def __init__(self):
        self.sessions = {}

    async def resolve(self, digest, **kwargs):
        return self.sessions.get(digest)


class Permissions:
    async def snapshot(self, identity, *, binding):
        return PermissionSnapshot(
            binding=binding,
            revision=identity.authorization_revision,
            permissions=frozenset({"read", "write"}),
            roles=frozenset({"reader"}),
        )


class SqlRules:
    def __init__(self, database, rules, members, revisions):
        self.database, self.table, self.members = database, rules, members
        self.revisions = revisions
        self.calls = {"rules": 0, "descendants": 0, "users": 0, "revision": 0}
        self.failure = None
        self.wait = None

    async def rules(self, identity):
        self.calls["rules"] += 1
        if self.failure is not None:
            raise self.failure
        if self.wait is not None:
            await self.wait.wait()
        async with self.database.read_session(force_primary=True) as session:
            rows = (
                (
                    await session.execute(
                        select(self.table).where(self.table.c.member == identity.account_id)
                    )
                )
                .mappings()
                .all()
            )
        return tuple(
            DataScopeRule(
                scope=DataScope.from_code(row["scope"]),
                department_ids=frozenset(row["departments"]),
            )
            for row in rows
        )

    async def descendants(self, identity, department_id):
        self.calls["descendants"] += 1
        descendants = (
            select(self.members.c.department)
            .where(self.members.c.parent == department_id)
            .cte("permission_descendants", recursive=True)
        )
        descendants = descendants.union(
            select(self.members.c.department).join(
                descendants, self.members.c.parent == descendants.c.department
            )
        )
        async with self.database.read_session(force_primary=True) as session:
            return frozenset((await session.scalars(select(descendants.c.department))).all())

    async def users(self, identity, department_ids):
        self.calls["users"] += 1
        async with self.database.read_session(force_primary=True) as session:
            return frozenset(
                (
                    await session.scalars(
                        select(self.members.c.member).where(
                            self.members.c.department.in_(department_ids)
                        )
                    )
                ).all()
            )

    async def revision(self, identity):
        self.calls["revision"] += 1
        async with self.database.read_session(force_primary=True) as session:
            return await session.scalar(
                select(self.revisions.c.revision).where(
                    self.revisions.c.member == identity.account_id
                )
            )


class PermissionCase:
    def issue(self, *, member="m1", department="d1"):
        token = OpaqueToken.generate()
        identity = LoginSession(
            application_id=self.security.settings.application_id,
            domain="admin",
            token_digest=OpaqueToken.digest(token),
            session_id=uuid4().hex,
            family_id=uuid4().hex,
            account_id=member,
            realm=SecurityRealm.ACCOUNT,
            expires_at=datetime.now(UTC) + timedelta(minutes=10),
            revoked=False,
            account_enabled=True,
            credential_revision=1,
            current_credential_revision=1,
            authorization_revision=self.revisions[member],
            scopes=frozenset(),
            dept_id=department,
        )
        self.tokens.sessions[identity.token_digest] = identity
        return token, identity

    @asynccontextmanager
    async def enter(self, token=None):
        if token is None:
            token, _ = self.issue()
        with self.application.execution():
            async with self.security.authorized(token, self.route):
                yield self

    async def set_rules(self, *scopes, member="m1", custom=()):
        previous = self.revisions.get(member)
        revision = "1" if previous is None else str(int(previous) + 1)
        with self.application.execution():
            async with self.database.transaction() as session:
                await session.execute(delete(self.rules).where(self.rules.c.member == member))
                if scopes:
                    await session.execute(
                        insert(self.rules),
                        [
                            dict(
                                id=uuid4().hex,
                                member=member,
                                scope=scope.code,
                                departments=list(custom) if scope is DataScope.DEPT_CUSTOM else [],
                            )
                            for scope in scopes
                        ],
                    )
                if previous is None:
                    await session.execute(
                        insert(self.provider.revisions).values(member=member, revision=revision)
                    )
                else:
                    await session.execute(
                        update(self.provider.revisions)
                        .where(self.provider.revisions.c.member == member)
                        .values(revision=revision)
                    )
        self.revisions[member] = revision
        for digest, identity in tuple(self.tokens.sessions.items()):
            if identity.account_id == member:
                self.tokens.sessions[digest] = identity.model_copy(
                    update={"authorization_revision": revision}
                )

    async def ids(self, statement=None):
        async with self.database.read_session() as session:
            return sorted(
                (
                    await session.scalars(select(self.Item.id) if statement is None else statement)
                ).all()
            )


@pytest.fixture(params=TARGETS, ids=lambda target: target["name"])
def permission_target(request):
    return request.param


@pytest.fixture
async def permission_case(permission_target, config_dir, tmp_path, request):
    suffix = uuid4().hex[:12]
    options = getattr(request, "param", {})
    model_scope = options.get("model_scope", "both")
    user_attribute = "owner" if options.get("renamed") else "user_id"
    metadata = MetaData()
    item_table, child_table = "dp_item_" + suffix, "dp_child_" + suffix
    Item = type(
        "Item_" + suffix,
        (BaseDO,),
        {
            "__tablename__": item_table,
            "metadata": metadata,
            "__table_args__": (UniqueConstraint("name"),),
            user_attribute: mapped_column("user_id", String(64), nullable=True),
            "dept_id": mapped_column(String(64), nullable=True),
            "name": mapped_column(String(64), nullable=False),
            "value": mapped_column(Integer, nullable=False),
        },
    )
    Child = type(
        "Child_" + suffix,
        (BaseDO,),
        {
            "__tablename__": child_table,
            "metadata": metadata,
            "user_id": mapped_column(String(64), nullable=True),
            "dept_id": mapped_column(String(64), nullable=True),
            "item_id": mapped_column(
                ForeignKey(item_table + ".id", ondelete="CASCADE"), nullable=False
            ),
            "name": mapped_column(String(64), nullable=False),
        },
    )
    Item.children = relationship(Child, lazy="selectin")
    if model_scope == "public":
        Item = public_data()(Item)
        Child = public_data()(Child)
    else:
        Item = data_permission(
            permission_type={"department": "dept_scope", "user": "user_scope", "both": "both"}[
                model_scope
            ],
            user_id_column=None if model_scope == "department" else "user_id",
            dept_id_column=None if model_scope == "user" else "dept_id",
        )(Item)
        Child = data_permission(
            permission_type="both",
            user_id_column="user_id",
            dept_id_column="dept_id",
            resource="child-records",
        )(Child)
    rules = Table(
        "dp_rules_" + suffix,
        metadata,
        Column("id", String(32), primary_key=True),
        Column("member", String(64)),
        Column("scope", Integer),
        Column("departments", JSON),
    )
    members = Table(
        "dp_members_" + suffix,
        metadata,
        Column("id", Integer, primary_key=True),
        Column("member", String(64)),
        Column("department", String(64)),
        Column("parent", String(64), nullable=True),
    )
    revisions = Table(
        "dp_revision_" + suffix,
        metadata,
        Column("member", String(64), primary_key=True),
        Column("revision", String(64)),
    )
    url = resolve_database_target_url(permission_target, tmp_path / "dp.sqlite")
    source = dict(name="primary", url=url, role="primary", weight=100, pool=None, tls=None)
    caching = getattr(request, "param", {}).get("cache", False)
    if caching and "DUSHAN_DP_REDIS_PORT" not in os.environ:
        pytest.skip("需要本轮独立 Redis")
    cache_values = (
        {
            "enabled": True,
            "host": "127.0.0.1",
            "port": int(os.environ["DUSHAN_DP_REDIS_PORT"]),
        }
        if caching
        else {"enabled": False}
    )
    app = StarterServer.create_app(
        base_dir=config_dir(
            {
                "banner": {"enabled": False},
                "config": {
                    "models": {
                        "cache": cache_values,
                        "database": {
                            "enabled": True,
                            "health_check_enabled": False,
                            "slow_query_enabled": False,
                            "sources": [source],
                        },
                    }
                },
            }
        ),
        environ={},
    )
    schema = create_async_engine(url)
    assert_engine_matches_target(permission_target, schema)
    checkout = database_checkout(permission_target)
    bind_database_engine(schema.sync_engine, checkout)
    bind_application_database(app, checkout)
    async with owned_tables(schema, metadata):
        async with schema.begin() as connection:
            await connection.execute(
                insert(Item.__table__),
                [
                    dict(
                        id=i,
                        user_id=m,
                        dept_id=d,
                        name=f"row-{i}",
                        value=i,
                        create_time=datetime.now(UTC).replace(tzinfo=None),
                        update_time=datetime.now(UTC).replace(tzinfo=None),
                    )
                    for i, m, d in (
                        (1, "m1", "d1"),
                        (2, "m2", "d1"),
                        (3, "m3", "d2"),
                        (4, "m4", "d3"),
                    )
                ],
            )
            await connection.execute(
                insert(Child.__table__),
                [
                    dict(
                        id=i,
                        item_id=p,
                        user_id=m,
                        dept_id=d,
                        name=f"child-{i}",
                        create_time=datetime.now(UTC).replace(tzinfo=None),
                        update_time=datetime.now(UTC).replace(tzinfo=None),
                    )
                    for i, p, m, d in (
                        (101, 1, "m1", "d1"),
                        (102, 1, "m3", "d2"),
                        (103, 3, "m1", "d1"),
                    )
                ],
            )
            await connection.execute(
                insert(members),
                [
                    dict(id=i, member=m, department=d, parent=p)
                    for i, m, d, p in (
                        (1, "m1", "d1", None),
                        (2, "m2", "d1", None),
                        (3, "m3", "d2", "d1"),
                        (4, "m4", "d3", "d2"),
                    )
                ],
            )
        async with app.router.lifespan_context(app):
            case = PermissionCase()
            case.app, case.application, case.database = (
                app,
                app.state.application_context,
                app.state.database,
            )
            case.Item, case.Child, case.rules, case.members, case.schema = (
                Item,
                Child,
                rules,
                members,
                schema,
            )
            case.route = RoutePolicy(realm=SecurityRealm.ACCOUNT, permissions=("read",))
            case.tokens = Tokens()
            case.revisions = {}
            case.provider = SqlRules(case.database, rules, members, revisions)
            with case.application.execution():
                case.context = case.application.container.get(SecurityContext)
                cache = case.application.container.get(CacheHandler)
            case.service = DataPermissionService(
                DataPermissionSettings.model_validate(
                    {
                        **ConfigFactory.values()["config"]["models"]["data_permission"],
                        "enabled": True,
                        "cache_enabled": caching,
                    }
                ),
                case.context,
                case.provider,
                cache,
            )
            case.security = SecurityService(
                SecuritySettings.model_validate(
                    {
                        **ConfigFactory.values()["config"]["models"]["security"],
                        "enabled": True,
                    }
                ),
                case.tokens,
                Permissions(),
                cache,
                case.context,
            )
            case.registry = DataPermissionRegistry(
                [
                    Item,
                    Child,
                    DataPermissionModel(rules, True),
                    DataPermissionModel(members, True),
                    DataPermissionModel(revisions, True),
                ]
            )
            case.policy = DataPermissionPolicy(case.registry, case.service)
            case.mapper = BaseMapper(Item)
            case.mapper.session_provider = case.database
            await case.security.open(data_access=case.service)
            with case.database.use_session_policy(case.policy):
                try:
                    await case.set_rules(DataScope.SELF)
                    yield case
                finally:
                    await case.security.close()
                    await case.service.close()
