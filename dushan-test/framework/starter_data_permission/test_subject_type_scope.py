from contextlib import asynccontextmanager
from datetime import UTC, datetime, timedelta
from uuid import uuid4

import pytest
from sqlalchemy import (
    BigInteger,
    Boolean,
    Column,
    Integer,
    MetaData,
    SmallInteger,
    String,
    Table,
    delete,
    func,
    insert,
    select,
    update,
)
from sqlalchemy.ext.asyncio import AsyncSession, create_async_engine
from sqlalchemy.orm import aliased, mapped_column

from fixtures.config_factory import ConfigFactory
from fixtures.database_fixtures import (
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
from framework.starter_data_permission.decorators.data_permission import data_permission
from framework.starter_data_permission.definitions.constants.data_permission_error_codes import (
    DataPermissionErrorCodes,
)
from framework.starter_data_permission.definitions.enums.data_scope import DataScope
from framework.starter_data_permission.exception.data_permission_exception import (
    DataPermissionException,
)
from framework.starter_data_permission.model.data_permission_model import DataPermissionModel
from framework.starter_data_permission.model.data_scope_rule import DataScopeRule
from framework.starter_database.model.base_do import BaseDO
from framework.starter_security.config.security_settings import SecuritySettings
from framework.starter_security.context.security_context import SecurityContext
from framework.starter_security.core.opaque_token import OpaqueToken
from framework.starter_security.core.security_service import SecurityService
from framework.starter_security.definitions.enums.security_realm import SecurityRealm
from framework.starter_security.model.login_session import LoginSession
from framework.starter_security.model.workload_identity import WorkloadIdentity
from framework.starter_web.routing.route_policy import RoutePolicy
from server.starter_server import StarterServer

from .conftest import Permissions, SqlRules, Tokens


class _StaticExemptions:
    """测试专用工作负载授权提供者，验证显式豁免不受主体类型过滤限制。"""

    def __init__(self, table_key: str):
        self.table_key = table_key

    async def authorize(self, identity, resource, operation, reason):
        return isinstance(identity, WorkloadIdentity)

    async def workload_actions(self, identity, capability):
        if capability == "log.write":
            return {self.table_key: frozenset({"insert"})}
        if capability == "log.clean":
            return {self.table_key: frozenset({"select", "delete"})}
        return {}

    async def workload_resources(self, identity, capability):
        return await self.workload_actions(identity, capability)


class _SubjectTypeCase:
    def issue(
        self,
        *,
        account_id: str = "101",
        domain: str = "admin",
        realm: SecurityRealm = SecurityRealm.ACCOUNT,
        department: str | None = "d1",
    ):
        token = OpaqueToken.generate()
        identity = LoginSession(
            application_id=self.security.settings.application_id,
            domain=domain,
            token_digest=OpaqueToken.digest(token),
            session_id=uuid4().hex,
            family_id=uuid4().hex,
            account_id=account_id,
            realm=realm,
            expires_at=datetime.now(UTC) + timedelta(minutes=10),
            revoked=False,
            account_enabled=True,
            credential_revision=1,
            current_credential_revision=1,
            authorization_revision=self.revisions.get(account_id, "1"),
            scopes=frozenset(),
            dept_id=None if realm is SecurityRealm.CLIENT else department,
        )
        self.tokens.sessions[identity.token_digest] = identity
        return token, identity

    @asynccontextmanager
    async def enter(
        self,
        *,
        account_id: str = "101",
        domain: str = "admin",
        realm: SecurityRealm = SecurityRealm.ACCOUNT,
        department: str | None = "d1",
    ):
        token, _ = self.issue(
            account_id=account_id, domain=domain, realm=realm, department=department
        )
        route = RoutePolicy(realm=realm, domain=domain, permissions=("read",))
        with self.application.execution():
            async with self.security.authorized(token, route):
                yield self

    @asynccontextmanager
    async def enter_workload(self, capability: str):
        workload = WorkloadIdentity(
            application_id=self.security.settings.application_id,
            domain=self.security.settings.default_domain,
            service_id="module_infra",
            audience=self.security.settings.application_id,
            capabilities=frozenset({capability}),
            expires_at=datetime.now(UTC) + timedelta(minutes=5),
        )
        with self.application.execution():
            with self.context._scope():
                self.context._install_workload(workload)
                async with self.service.enter(workload, capability=capability):
                    yield self

    async def set_rules(
        self, *scopes: DataScope, member: str = "101", custom: tuple[str, ...] = ()
    ):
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
                                departments=",".join(custom)
                                if scope is DataScope.DEPT_CUSTOM
                                else "",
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

    async def ids(self, statement=None):
        async with self.database.read_session() as session:
            return sorted(
                (
                    await session.scalars(select(self.Log.id) if statement is None else statement)
                ).all()
            )


@pytest.fixture
async def subject_type_case(permission_target, config_dir, tmp_path, request):
    suffix = uuid4().hex[:12]
    options = getattr(request, "param", {})
    user_type_values = options.get("user_type_values", {"admin": 2})
    chunk_size = options.get("in_clause_chunk_size", 500)
    with_dept = options.get("with_dept", False)
    renamed = options.get("renamed", False)
    metadata = MetaData()
    table_name = "dp_subject_log_" + suffix
    type_attr = "subject_kind" if renamed else "user_type"
    columns = {
        "__tablename__": table_name,
        "metadata": metadata,
        "user_id": mapped_column(BigInteger, nullable=True),
        type_attr: mapped_column("user_type", SmallInteger, nullable=False),
        "status": mapped_column(SmallInteger, nullable=False, default=0),
        "label": mapped_column(String(64), nullable=False),
    }
    if with_dept:
        columns["dept_id"] = mapped_column(String(64), nullable=True)
    Log = type("SubjectLog_" + suffix, (BaseDO,), columns)
    Log = data_permission(
        permission_type="both" if with_dept else "user_scope",
        user_id_column="user_id",
        dept_id_column="dept_id" if with_dept else None,
        user_type_column="user_type",
        user_type_values=user_type_values,
    )(Log)
    rules = Table(
        "dp_subject_rules_" + suffix,
        metadata,
        Column("id", String(32), primary_key=True),
        Column("member", String(64)),
        Column("scope", Integer),
        Column("departments", String(128)),
    )
    members = Table(
        "dp_subject_members_" + suffix,
        metadata,
        Column("id", Integer, primary_key=True),
        Column("member", String(64)),
        Column("department", String(64)),
        Column("parent", String(64), nullable=True),
    )
    revisions = Table(
        "dp_subject_rev_" + suffix,
        metadata,
        Column("member", String(64), primary_key=True),
        Column("revision", String(64)),
    )
    url = resolve_database_target_url(permission_target, tmp_path / "dp_subject.sqlite")
    source = dict(name="primary", url=url, role="primary", weight=100, pool=None, tls=None)
    app = StarterServer.create_app(
        base_dir=config_dir(
            {
                "banner": {"enabled": False},
                "config": {
                    "models": {
                        "cache": {"enabled": False},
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
    checkout = database_checkout(permission_target)
    bind_database_engine(schema.sync_engine, checkout)
    bind_application_database(app, checkout)
    async with owned_tables(schema, metadata):
        now = datetime.now(UTC).replace(tzinfo=None)
        seed_rows = [
            (1, 101, 2, "d1", "admin-101"),
            (2, 101, 1, "d1", "member-101"),
            (3, 101, 3, "d1", "client-101"),
            (4, None, 0, None, "anon"),
            (5, 102, 2, "d1", "admin-102"),
            (6, 102, 1, "d1", "member-102"),
            (7, 103, 2, "d2", "admin-103"),
            (8, 103, 1, "d2", "member-103"),
        ]
        async with schema.begin() as connection:
            payloads = []
            for row_id, uid, utype, dept, label in seed_rows:
                item = {
                    "id": row_id,
                    "user_id": uid,
                    "user_type": utype,
                    "status": 0,
                    "label": label,
                    "create_time": now,
                    "update_time": now,
                }
                if with_dept:
                    item["dept_id"] = dept
                payloads.append(item)
            await connection.execute(insert(Log.__table__), payloads)
            await connection.execute(
                insert(members),
                [
                    dict(id=1, member="101", department="d1", parent=None),
                    dict(id=2, member="102", department="d1", parent=None),
                    dict(id=3, member="103", department="d2", parent="d1"),
                ],
            )
        async with app.router.lifespan_context(app):
            case = _SubjectTypeCase()
            case.app = app
            case.application = app.state.application_context
            case.database = app.state.database
            case.Log = Log
            case.rules = rules
            case.members = members
            case.schema = schema
            case.tokens = Tokens()
            case.revisions = {}

            class _RuleProvider(SqlRules):
                async def rules(self, identity):
                    self.calls["rules"] += 1
                    async with self.database.read_session(force_primary=True) as session:
                        rows = (
                            (
                                await session.execute(
                                    select(self.table).where(
                                        self.table.c.member == identity.account_id
                                    )
                                )
                            )
                            .mappings()
                            .all()
                        )
                    return tuple(
                        DataScopeRule(
                            scope=DataScope.from_code(row["scope"]),
                            department_ids=frozenset(
                                item for item in row["departments"].split(",") if item
                            )
                            if row["departments"]
                            else frozenset(),
                        )
                        for row in rows
                    )

            case.provider = _RuleProvider(case.database, rules, members, revisions)
            with case.application.execution():
                case.context = case.application.container.get(SecurityContext)
                cache = case.application.container.get(CacheHandler)
            case.service = DataPermissionService(
                DataPermissionSettings.model_validate(
                    {
                        **ConfigFactory.values()["config"]["models"]["data_permission"],
                        "enabled": True,
                        "cache_enabled": False,
                        "in_clause_chunk_size": chunk_size,
                    }
                ),
                case.context,
                case.provider,
                cache,
            )
            case.service.exemptions = _StaticExemptions(Log.__table__.key)
            case.security = SecurityService(
                SecuritySettings.model_validate(
                    {
                        **ConfigFactory.values()["config"]["models"]["security"],
                        "enabled": True,
                        "domains": ["admin", "member"],
                        "default_domain": "admin",
                    }
                ),
                case.tokens,
                Permissions(),
                cache,
                case.context,
            )
            case.registry = DataPermissionRegistry(
                [
                    Log,
                    DataPermissionModel(rules, True),
                    DataPermissionModel(members, True),
                    DataPermissionModel(revisions, True),
                ]
            )
            case.policy = DataPermissionPolicy(case.registry, case.service)
            await case.security.open(data_access=case.service)
            with case.database.use_session_policy(case.policy):
                try:
                    await case.set_rules(DataScope.SELF, member="101")
                    yield case
                finally:
                    await case.security.close()
                    await case.service.close()


def test_subject_type_model_declaration_validates_strictly():
    """主体类型声明在模型定义期即拒绝缺失、类型错配、列复用和非法域映射。"""
    metadata = MetaData()
    table = Table(
        "dp_subject_validation",
        metadata,
        Column("id", Integer, primary_key=True),
        Column("user_id", BigInteger, nullable=True),
        Column("dept_id", BigInteger, nullable=True),
        Column("user_type", SmallInteger, nullable=False),
        Column("code_type", String(16), nullable=False),
        Column("flag", Boolean, nullable=False),
    )
    for kwargs in (
        dict(public=True, user_type_column="user_type", user_type_values={"admin": 2}),
        dict(public=False, user_column="user_id", user_type_column="user_type"),
        dict(public=False, user_column="user_id", user_type_values={"admin": 2}),
        dict(
            public=False,
            department_column="dept_id",
            user_type_column="user_type",
            user_type_values={"admin": 2},
        ),
        dict(
            public=False,
            user_column="user_id",
            user_type_column="missing_col",
            user_type_values={"admin": 2},
        ),
        dict(
            public=False,
            user_column="user_id",
            user_type_column="user_id",
            user_type_values={"admin": 2},
        ),
        dict(
            public=False,
            user_column="user_id",
            user_type_column="flag",
            user_type_values={"admin": True},
        ),
        dict(
            public=False,
            user_column="user_id",
            user_type_column="user_type",
            user_type_values={},
        ),
        dict(
            public=False,
            user_column="user_id",
            user_type_column="user_type",
            user_type_values={"": 2},
        ),
        dict(
            public=False,
            user_column="user_id",
            user_type_column="user_type",
            user_type_values={" admin ": 2},
        ),
        dict(
            public=False,
            user_column="user_id",
            user_type_column="user_type",
            user_type_values={"admin": "2"},
        ),
        dict(
            public=False,
            user_column="user_id",
            user_type_column="user_type",
            user_type_values={"admin": True},
        ),
        dict(
            public=False,
            user_column="user_id",
            user_type_column="code_type",
            user_type_values={"admin": 2},
        ),
        dict(
            public=False,
            user_column="user_id",
            user_type_column="code_type",
            user_type_values={"admin": " "},
        ),
    ):
        with pytest.raises(ValueError):
            DataPermissionModel(table, **kwargs)

    with pytest.raises(ValueError):
        data_permission(
            permission_type="dept_scope",
            dept_id_column="dept_id",
            user_type_column="user_type",
            user_type_values={"admin": 2},
        )
    with pytest.raises(ValueError):
        data_permission(
            permission_type="user_scope",
            user_id_column="user_id",
            user_type_column="user_type",
        )

    source_map = {"admin": 2}
    model = DataPermissionModel(
        table, False, "user_id", user_type_column="user_type", user_type_values=source_map
    )
    source_map["member"] = 1
    assert dict(model.user_type_values) == {"admin": 2}
    assert model.authority_columns == ("user_id", "user_type")


async def test_restricted_admin_isolated_from_same_id_member_client_and_anonymous(
    subject_type_case,
):
    """本人与部门范围只允许匹配认证域主体类型且编号在授权集内的记录，读写与自连接均隔离。"""
    case = subject_type_case
    Log = case.Log
    table = Log.__table__
    alias = aliased(Log)

    async with case.enter(account_id="101", domain="admin"):
        assert await case.ids() == [1]
        assert await case.ids(select(table.c.id)) == [1]
        assert await case.ids(select(alias.id)) == [1]
        assert await case.ids(select(Log.id).where(Log.user_type == 1)) == []
        assert await case.ids(select(Log.id).where(Log.user_type == 3)) == []
        assert await case.ids(select(Log.id).where(Log.user_type == 0)) == []
        async with case.database.read_session() as session:
            assert await session.scalar(select(func.count()).select_from(table)) == 1
            assert await session.get(Log, 2) is None
            assert await session.get(Log, 3) is None
            assert await session.get(Log, 4) is None

        for target_id in (2, 3, 4, 5, 6):
            with pytest.raises(DataPermissionException) as caught:
                async with case.database.transaction() as session:
                    await session.execute(
                        update(table).where(table.c.id == target_id).values(status=1)
                    )
            assert caught.value.error_code is DataPermissionErrorCodes.WRITE
            with pytest.raises(DataPermissionException) as caught:
                async with case.database.transaction() as session:
                    await session.execute(delete(table).where(table.c.id == target_id))
            assert caught.value.error_code is DataPermissionErrorCodes.WRITE

        with pytest.raises(DataPermissionException) as caught:
            async with case.database.transaction() as session:
                await session.execute(update(table).where(table.c.id == 1).values(user_type=1))
        assert caught.value.error_code is DataPermissionErrorCodes.WRITE

        with pytest.raises(DataPermissionException) as caught:
            async with case.database.transaction() as session:
                own = await session.get(Log, 1)
                own.user_type = 1
                await session.flush()
        assert caught.value.error_code is DataPermissionErrorCodes.WRITE

        for bad_row in (
            dict(id=90, user_id=101, user_type=1, status=0, label="bad-member"),
            dict(id=91, user_id=101, user_type=3, status=0, label="bad-client"),
            dict(id=92, user_id=None, user_type=0, status=0, label="bad-anon"),
            dict(id=93, user_id=102, user_type=2, status=0, label="bad-other-admin"),
        ):
            with pytest.raises(DataPermissionException) as caught:
                async with case.database.transaction() as session:
                    session.add(Log(**bad_row))
                    await session.flush()
            assert caught.value.error_code is DataPermissionErrorCodes.WRITE

        async with case.database.transaction() as session:
            own = await session.get(Log, 1)
            own.status = 1
            session.add(Log(id=94, user_id=101, user_type=2, status=0, label="own-new"))
        assert await case.ids() == [1, 94]

    async with AsyncSession(case.schema, expire_on_commit=False) as external:
        detached_member = await external.get(Log, 2)
        assert detached_member is not None
        assert detached_member.status == 0
    async with case.enter(account_id="101", domain="admin"):
        with pytest.raises(DataPermissionException) as caught:
            async with case.database.transaction() as session:
                session.add(detached_member)
                detached_member.status = 1
                await session.flush()
        assert caught.value.error_code is DataPermissionErrorCodes.WRITE

    await case.set_rules(DataScope.DEPT_ONLY, member="101")
    async with case.enter(account_id="101", domain="admin"):
        assert await case.ids() == [1, 5, 94]
        with pytest.raises(DataPermissionException) as caught:
            async with case.database.transaction() as session:
                await session.execute(update(table).where(table.c.id == 6).values(status=1))
        assert caught.value.error_code is DataPermissionErrorCodes.WRITE
        async with case.database.transaction() as session:
            result = await session.execute(update(table).where(table.c.id == 5).values(status=1))
            assert result.rowcount == 1

    await case.set_rules(DataScope.DEPT_AND_CHILD, member="101")
    async with case.enter(account_id="101", domain="admin"):
        assert await case.ids() == [1, 5, 7, 94]

    await case.set_rules(DataScope.ALL, member="101")
    async with case.enter(account_id="101", domain="admin"):
        assert await case.ids() == [1, 2, 3, 4, 5, 6, 7, 8, 94]
        assert await case.ids(select(Log.id).where(Log.user_type == 1)) == [2, 6, 8]
        assert await case.ids(select(Log.id).where(Log.user_type == 3)) == [3]
        async with case.database.transaction() as session:
            result = await session.execute(update(table).where(table.c.id == 2).values(status=2))
            assert result.rowcount == 1

    async with case.enter_workload("log.write"):
        async with case.database.transaction() as session:
            session.add_all(
                [
                    Log(id=95, user_id=101, user_type=1, status=0, label="wl-member"),
                    Log(id=96, user_id=101, user_type=3, status=0, label="wl-client"),
                    Log(id=97, user_id=None, user_type=0, status=0, label="wl-anon"),
                ]
            )
    async with case.enter_workload("log.clean"):
        async with case.database.transaction() as session:
            result = await session.execute(delete(table).where(table.c.id.in_([95, 96, 97])))
            assert result.rowcount == 3


async def test_unmapped_domain_and_client_realm_cannot_access_admin_typed_rows(subject_type_case):
    """未映射认证域的账号与机器客户端在非全量模式下对主体类型受控表均无访问权。"""
    case = subject_type_case
    await case.set_rules(DataScope.SELF, member="101")
    async with case.enter(account_id="101", domain="member", department=None):
        assert await case.ids() == []
        with pytest.raises(DataPermissionException) as caught:
            async with case.database.transaction() as session:
                session.add(case.Log(id=98, user_id=101, user_type=2, status=0, label="forged"))
                await session.flush()
        assert caught.value.error_code is DataPermissionErrorCodes.WRITE

    await case.set_rules(member="client:101")
    async with case.enter(
        account_id="client:101", domain="admin", realm=SecurityRealm.CLIENT, department=None
    ):
        assert await case.ids() == []


@pytest.mark.parametrize(
    "subject_type_case",
    [{"user_type_values": {"admin": 2, "member": 1}}],
    indirect=True,
)
async def test_multi_domain_subject_type_mapping_isolates_admin_and_member_with_same_id(
    subject_type_case,
):
    """多域映射时同编号管理员与会员各自仅见本域类型的记录。"""
    case = subject_type_case
    async with case.enter(account_id="101", domain="admin"):
        assert await case.ids() == [1]
    async with case.enter(account_id="101", domain="member", department=None):
        assert await case.ids() == [2]


@pytest.mark.parametrize(
    "subject_type_case",
    [{"in_clause_chunk_size": 1}],
    indirect=True,
)
async def test_chunked_in_clauses_keep_subject_type_conjunction_precedence(subject_type_case):
    """用户编号集合分片产生多个 OR 子句时，主体类型条件必须包裹整组 OR，防止后续分片泄漏异类记录。"""
    case = subject_type_case
    await case.set_rules(DataScope.DEPT_ONLY, member="101")
    async with case.enter(account_id="101", domain="admin"):
        assert await case.ids() == [1, 5]


@pytest.mark.parametrize(
    "subject_type_case",
    [{"with_dept": True, "renamed": True}],
    indirect=True,
)
async def test_renamed_subject_type_property_and_dept_change_guard(subject_type_case):
    """重命名 ORM 属性名时主体类型条件仍生效，且跨类型记录的部门变更被拒绝。"""
    case = subject_type_case
    await case.set_rules(DataScope.DEPT_CUSTOM, member="101", custom=("d1", "d2"))
    async with case.enter(account_id="101", domain="admin"):
        assert await case.ids() == [1, 5, 7]
        with pytest.raises(DataPermissionException) as caught:
            async with case.database.transaction() as session:
                own = await session.get(case.Log, 1)
                own.subject_kind = 1
                await session.flush()
        assert caught.value.error_code is DataPermissionErrorCodes.WRITE
        async with case.database.transaction() as session:
            own = await session.get(case.Log, 1)
            own.dept_id = "d2"
            await session.flush()
        async with case.database.read_session() as session:
            assert (await session.get(case.Log, 1)).dept_id == "d2"

        with pytest.raises(DataPermissionException) as caught:
            async with case.database.transaction() as session:
                await session.execute(
                    update(case.Log.__table__)
                    .where(case.Log.__table__.c.id == 2)
                    .values(dept_id="d2")
                )
        assert caught.value.error_code is DataPermissionErrorCodes.WRITE

    async with AsyncSession(case.schema, expire_on_commit=False) as external:
        detached_member = await external.get(case.Log, 2)
        assert detached_member is not None
        assert detached_member.dept_id == "d1"
    async with case.enter(account_id="101", domain="admin"):
        with pytest.raises(DataPermissionException) as caught:
            async with case.database.transaction() as session:
                session.add(detached_member)
                detached_member.dept_id = "d2"
                await session.flush()
        assert caught.value.error_code is DataPermissionErrorCodes.WRITE

    async with AsyncSession(case.schema, expire_on_commit=False) as external:
        unchanged_member = await external.get(case.Log, 2)
        assert unchanged_member is not None
        assert unchanged_member.dept_id == "d1"
