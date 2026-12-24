import importlib
from contextlib import asynccontextmanager
from datetime import datetime, timedelta, timezone
from uuid import uuid4

import pytest
from fastapi import APIRouter
from httpx import ASGITransport, AsyncClient
from sqlalchemy import insert, update
from sqlalchemy.ext.asyncio import create_async_engine

from fixtures.cache_fixtures import load_redis_endpoint
from fixtures.database_fixtures import (
    bind_application_database,
    bind_database_engine,
    database_checkout,
    owned_tables,
)
from framework.starter_security.bizlog.biz_log_service import BizLogService
from framework.starter_security.core.opaque_token import OpaqueToken
from framework.starter_security.definitions.enums.security_realm import SecurityRealm
from framework.starter_security.integration.security_access import SecurityAccess
from framework.starter_security.model.identity_binding import IdentityBinding
from framework.starter_security.model.login_session import LoginSession
from framework.starter_security.model.permission_snapshot import PermissionSnapshot
from framework.starter_web.routing.route_policy import RoutePolicy
from framework.starter_web.routing.router_registration import RouterRegistration
from server.starter_server import StarterServer

from .providers import metadata, permissions, sessions

ADAPTERS = """
from framework.starter_di.decorators.components import service
from framework.starter_security.spi.token_provider import TokenProvider
from framework.starter_security.spi.permission_provider import PermissionProvider
from framework.starter_security.bizlog.log_record_provider import LogRecordProvider
from starter_security.providers import SqlTokenProvider, SqlPermissionProvider, SqlLogRecordProvider

@service(interface=TokenProvider)
class Tokens(SqlTokenProvider): pass

@service(interface=PermissionProvider)
class Permissions(SqlPermissionProvider): pass

@service(interface=LogRecordProvider)
class Audit(SqlLogRecordProvider): pass
"""


class SecurityCase:
    def __init__(self, app, client):
        self.app, self.client = app, client
        self.service = app.state.security
        self.database = app.state.database
        self.application = app.state.application_context

    async def issue(self, *, granted=("read",), roles=("reader",), **changes):
        token = OpaqueToken.generate()
        state = dict(
            application_id=self.service.settings.application_id,
            domain=self.service.settings.default_domain,
            token_digest=OpaqueToken.digest(token),
            session_id=uuid4().hex,
            family_id=uuid4().hex,
            account_id="account-1",
            realm=SecurityRealm.ACCOUNT,
            expires_at=datetime.now(timezone.utc) + timedelta(minutes=5),
            revoked=False,
            account_enabled=True,
            credential_revision=1,
            current_credential_revision=1,
            authorization_revision="1",
            scopes=frozenset({"profile"}),
        )
        session = LoginSession(**{**state, **changes})
        with self.application.execution():
            async with self.database.transaction() as db:
                await db.execute(
                    insert(sessions).values(
                        digest=session.token_digest, data=session.model_dump(mode="json")
                    )
                )
                await self._permissions(db, session, granted, roles)
        return token, session

    async def _permissions(self, db, session, granted, roles):
        snapshot = PermissionSnapshot(
            binding=IdentityBinding.build(session),
            revision=session.authorization_revision,
            permissions=frozenset(granted),
            roles=frozenset(roles),
        )
        await db.execute(
            insert(permissions).values(
                binding=snapshot.binding,
                revision=snapshot.revision,
                data=snapshot.model_dump(mode="json"),
            )
        )

    async def change(self, session, *, granted=None, roles=(), **changes):
        current = session.model_copy(update=changes)
        with self.application.execution():
            async with self.database.transaction() as db:
                await db.execute(
                    update(sessions)
                    .where(sessions.c.digest == session.token_digest)
                    .values(data=current.model_dump(mode="json"))
                )
                if granted is not None:
                    await self._permissions(db, current, granted, roles)
        return current

    async def get(self, token=None, path="/protected", **kwargs):
        headers = {} if token is None else {"Authorization": "Bearer " + token}
        headers.update(kwargs.pop("headers", {}))
        return await self.client.get(path, headers=headers, **kwargs)


@pytest.fixture
def security_module(module_package):
    name = "security_case_" + uuid4().hex
    module_package(name, name=name, scan_roots=(".",), files={"adapters.py": ADAPTERS})
    return name


@pytest.fixture
def security_factory(config_dir, tmp_path, security_module, module_package):
    @asynccontextmanager
    async def build(
        *,
        cache=False,
        audit=False,
        messages=None,
        workloads=None,
        policy=None,
        router=None,
        debug=False,
        database_target=None,
        **security,
    ):
        target = load_redis_endpoint("DUSHAN_SECURITY_TEST_REDIS") if cache else None
        if cache and target is None:
            pytest.skip("cached=True 需要本轮私有 Redis DUSHAN_SECURITY_TEST_REDIS")
        identifier = uuid4().hex
        url = (
            database_target["url"]
            if database_target is not None
            else f"sqlite+aiosqlite:///{(tmp_path / (identifier + '.sqlite')).as_posix()}"
        )
        values = {
            "server": {"debug": debug},
            "expression": {"enabled": audit},
            "banner": {"enabled": False},
            "modules": {
                "packages": ["framework", security_module],
                "enabled": ["framework", security_module],
            },
            "config": {
                "models": {
                    "security": {
                        "enabled": True,
                        "application_id": "a" + identifier,
                        "permission_cache_enabled": cache,
                        "bizlog_enabled": audit,
                        **security,
                    },
                    "database": {
                        "enabled": True,
                        "health_check_enabled": False,
                        "slow_query_enabled": False,
                        "sources": [
                            dict(
                                name="primary",
                                url=url,
                                role="primary",
                                weight=100,
                                pool=None,
                                tls=None,
                            )
                        ],
                    },
                }
            },
        }
        if target is not None:
            values["config"]["models"]["cache"] = {
                "enabled": True,
                **target,
                "clients": [{"name": "default", "db": 0}],
            }
        if router is None:
            router = APIRouter()

            async def who():
                session = app.state.security.context.require()
                return {"account": session.account_id}

            if policy is None:
                route_policy = RoutePolicy(("read",))
            else:
                if not isinstance(policy, RoutePolicy):
                    raise TypeError(
                        f"policy 必须为 RoutePolicy 或 None，实际为 {type(policy).__name__}"
                    )
                route_policy = policy
            router.add_api_route("/protected", route_policy(who))
            router.add_api_route("/public", RoutePolicy.public()(lambda: {"public": True}))
        optional = "security_optional_" + identifier
        source = "from framework.starter_di.decorators.components import service\n"
        for name, interface, package, methods, instance in (
            (
                "messages",
                "MessageSecurityProvider",
                "message_security_provider",
                ("issue", "verify", "issue_workload", "verify_workload"),
                messages,
            ),
            ("workloads", "WorkloadProvider", "workload_provider", ("authenticate",), workloads),
        ):
            if instance is None:
                continue
            source += f"from framework.starter_security.spi.{package} import {interface}\n"
            source += f"@service(interface={interface})\n"
            source += f"class Bound{interface}({interface}):\n    def __init__(self):\n        self.delegate = {name}\n"
            for method in methods:
                source += (
                    f"    async def {method}(self, *args, **kwargs):\n"
                    f"        return await self.delegate.{method}(*args, **kwargs)\n"
                )
        module_package(optional, files={"adapters.py": source})
        optional_module = importlib.import_module(optional + ".adapters")
        optional_module.messages, optional_module.workloads = messages, workloads
        values["modules"]["packages"].append(optional)
        values["modules"]["enabled"].append(optional)
        app = StarterServer.create_app(
            base_dir=config_dir(values),
            environ={},
            routers=(RouterRegistration(router),),
            access_provider=SecurityAccess(),
        )
        schema = create_async_engine(url)
        if database_target is not None:
            checkout = database_checkout(database_target)
            bind_database_engine(schema.sync_engine, checkout)
            bind_application_database(app, checkout)
        async with owned_tables(schema, metadata), app.router.lifespan_context(app):
            async with AsyncClient(
                transport=ASGITransport(app, raise_app_exceptions=False), base_url="https://test"
            ) as client:
                case = SecurityCase(app, client)
                try:
                    yield case
                finally:
                    if cache:
                        redis = app.state.cache.get_client("default")
                        keys = [
                            key
                            async for key in redis.scan_iter(
                                match=f"security:permissions:{case.service.settings.application_id}:*"
                            )
                        ]
                        if keys:
                            await redis.delete(*keys)
            if audit:
                with case.application.execution():
                    assert (
                        case.application.get_bean(BizLogService).resources()["active_operations"]
                        == 0
                    )
        assert case.service.resources() == {"state": "closed", "active_operations": 0}
        assert app.state.application_context is None and app.state.database is None

    return build
