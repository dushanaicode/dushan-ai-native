import importlib
from contextlib import asynccontextmanager
from datetime import UTC, datetime
from types import SimpleNamespace
from uuid import uuid4

from sqlalchemy import insert
from sqlalchemy.ext.asyncio import create_async_engine

from fixtures.config_factory import ConfigFactory
from fixtures.database_fixtures import owned_tables, resolve_database_target_url
from starter_websocket.provider_source import SOURCE


@asynccontextmanager
async def sql_feature(target, tmp_path, module_package):
    namespace = "s" + uuid4().hex[:10]
    package = "ws_records_" + namespace
    source = """
from sqlalchemy import MetaData, String, Integer
from sqlalchemy.orm import mapped_column
from framework.starter_data_permission.public import DataPermissionProvider, DataScope, DataScopeRule, data_permission
from framework.starter_database.model.base_do import BaseDO
from framework.starter_di.decorators.components import service

metadata = MetaData()
@data_permission(permission_type="user_scope", user_id_column="user_id")
class Record(BaseDO):
    __tablename__ = "__TABLE__"
    metadata = metadata
    user_id = mapped_column(String(64), nullable=False)
    name = mapped_column(String(64), nullable=False)
    value = mapped_column(Integer, nullable=False)

@service(interface=DataPermissionProvider)
class RecordRules(DataPermissionProvider):
    async def rules(self, session): return (DataScopeRule(scope=DataScope.SELF),)
    async def descendants(self, session, department_id): return frozenset()
    async def users(self, session, department_ids): return frozenset()
    async def revision(self, session): return session.authorization_revision
""".replace("__TABLE__", package)
    uri = resolve_database_target_url(target, tmp_path / "websocket.sqlite")
    module_package(package, scan_roots=(".",), files={"components.py": source})
    module = importlib.import_module(package + ".components")
    database = {
        **ConfigFactory.values()["config"]["models"]["database"],
        "enabled": True,
        "health_check_enabled": False,
        "sources": [dict(name="primary", url=uri, role="primary", weight=100, pool=None, tls=None)],
    }
    engine = create_async_engine(uri)
    async with owned_tables(engine, module.metadata):
        async with engine.begin() as connection:
            now = datetime.now(UTC).replace(tzinfo=None)
            audit = dict(create_time=now, update_time=now)
            await connection.execute(
                insert(module.Record.__table__),
                [
                    dict(
                        id=index,
                        user_id=member,
                        name=name,
                        value=index,
                        **audit,
                    )
                    for index, member, name in (
                        (1, "m1", "first-member"),
                        (2, "m2", "second-member"),
                        (3, "m3", "third-member"),
                    )
                ],
            )
        websocket_source = (
            SOURCE
            + f"""
from {package}.components import Record
from sqlalchemy import select
from framework.starter_database.session.session_provider import SessionProvider
from framework.starter_websocket.spi.socket_projection import SocketProjection

class RecordsPayload(BaseModel):
    ids: list[int]
    names: list[str]=[]

@service
class RecordsProjection(SocketProjection):
    def __init__(self,database: SessionProvider): self.database=database
    async def project(self,payload,context):
        async with self.database.read_session() as session:
            names=list((await session.scalars(select(Record.__table__.c.name).where(Record.id.in_(payload.ids),Record.value>0))).all())
        return RecordsPayload(ids=payload.ids,names=names)

@socket_event(EventDefinition(audience="test",type="records",payload=RecordsPayload,policy=read,projector=RecordsProjection))
class RecordsEvent:
    pass

@socket_handler(HandlerDefinition(audience="test",type="records",payload=RecordsPayload,policy=read))
class RecordsHandler(SocketHandler):
    async def handle(self,payload,context): await context.reply("records",payload)

@controller("/api/ws-sql")
class SqlController:
    def __init__(self,database: SessionProvider,service: WebSocketService): self.database,self.service=database,service
    @route("/pool",policy=send)
    async def pool(self): return self.database.get_metrics()
    @route("/send-direct",methods=("POST",),policy=policy)
    async def send_direct(self,command: SendInput):
        result=await self.service.send(command.target,command.message)
        return {{"accepted":result.accepted}}
"""
        )
        yield SimpleNamespace(
            namespace=namespace,
            package=package,
            source=websocket_source,
            module=module,
            engine=engine,
            models={"database": database, "data_permission": {"enabled": True}},
        )
