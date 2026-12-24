import asyncio
import os
import re
from datetime import datetime, timezone
from pathlib import Path
from types import SimpleNamespace

import pytest
from openpyxl import load_workbook
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker, create_async_engine

from fixtures.config_factory import ConfigFactory
from fixtures.database_fixtures import bind_database_engine, owned_mysql_checkout
from fixtures.resource_ownership import owned_mysql_database
from framework.common.enums import UserTypeEnum
from framework.common.page import PageResult, PageSettings
from framework.common.utils import ConversionUtils
from framework.starter_database.ddl.ddl_cli import DdlCli
from framework.starter_database.ddl.ddl_exporter import DdlExporter
from framework.starter_database.model.base import Base
from framework.starter_excel.config.excel_settings import ExcelSettings
from framework.starter_excel.public import ExcelWriter
from module_system.api.logger.dto.login_log_create_req_dto import LoginLogCreateReqDTO
from module_system.controller.admin.logger.vo.login_log.login_log_resp_vo import LoginLogRespVO
from module_system.dal.dataobject.logger.login_log_do import LoginLogDO
from module_system.definitions.enums.logger.logger_login_result_enum import LoggerLoginResultEnum
from module_system.definitions.enums.logger.login_log_type_enum import LoginLogTypeEnum
from module_system.service.logger.login_log_service_impl import LoginLogServiceImpl

_REPO_ROOT = Path(__file__).resolve().parents[2]
_SQL_ROOT = _REPO_ROOT / "dushan-backend/sql"
_DIALECTS = ("mysql", "tidb", "oceanbase", "postgresql", "opengauss", "kingbase", "dm")


def _extract_login_log_user_agent_line(sql_text: str) -> str:
    table_match = re.search(
        r"CREATE TABLE system_login_log \(\n(.*?)\n\)[^;]*;", sql_text, re.DOTALL
    )
    assert table_match is not None, "建表脚本缺少 system_login_log 定义"
    for line in table_match.group(1).splitlines():
        if line.strip().startswith("user_agent "):
            return line.strip()
    raise AssertionError("system_login_log 缺少 user_agent 列定义")


def test_login_log_model_and_seven_dialect_ddl_allow_nullable_user_agent():
    """登录日志持久化模型与七库建表脚本统一声明 user_agent 可空且保持 512 字符上限。"""
    column = LoginLogDO.__table__.columns["user_agent"]
    assert column.nullable is True
    assert column.type.length == 512

    DdlCli._import_models("module_system")
    for dialect in _DIALECTS:
        sql_path = _SQL_ROOT / dialect / "system/00_module_system.sql"
        sql_text = sql_path.read_text(encoding="utf-8")
        line = _extract_login_log_user_agent_line(sql_text)
        assert "NOT NULL" not in line, f"{dialect}: {line}"
        assert "512" in line, f"{dialect}: {line}"
        exported = DdlExporter(Base.metadata, dialect)._table(LoginLogDO.__table__)
        assert "NOT NULL" not in _extract_login_log_user_agent_line(exported)


@pytest.mark.asyncio
async def test_login_log_service_persists_omitted_none_empty_truncated_and_normal_user_agent():
    """登录日志服务在真实关系型表约束下完整支持省略、显式 None、空串、超长裁剪与正常浏览器标识。"""
    engine = create_async_engine("sqlite+aiosqlite:///:memory:")
    async with engine.begin() as conn:
        await conn.run_sync(lambda sync_conn: LoginLogDO.__table__.create(sync_conn))

    session_factory = async_sessionmaker(engine, class_=AsyncSession, expire_on_commit=False)

    class _SessionMapper:
        def __init__(self, session: AsyncSession) -> None:
            self._session = session

        async def insert(self, entity: LoginLogDO) -> LoginLogDO:
            return await _insert_row(self._session, entity)

    cases = [
        ("omitted", None, False),
        ("explicit_none", None, True),
        ("empty_str", "", True),
        ("over_limit", "U" * 700, True),
        ("normal_ua", "Mozilla/5.0 (Windows NT 10.0; Win64; x64)", True),
    ]

    async with asyncio.timeout(30):
        async with session_factory() as session:
            service = LoginLogServiceImpl()
            service.login_log_mapper = _SessionMapper(session)

            for username, raw_ua, include_field in cases:
                payload = {
                    "log_type": LoginLogTypeEnum.LOGIN_USERNAME.code,
                    "trace_id": f"trace-{username}",
                    "user_id": 1001,
                    "user_type": UserTypeEnum.ADMIN.code,
                    "username": username,
                    "result": LoggerLoginResultEnum.SUCCESS.code,
                    "user_ip": "192.0.2.10",
                }
                if include_field:
                    payload["user_agent"] = raw_ua
                dto = LoginLogCreateReqDTO(**payload)
                await LoginLogServiceImpl.create_login_log.__wrapped__(service, dto)

            await session.commit()
            rows = list(
                (await session.scalars(select(LoginLogDO).order_by(LoginLogDO.id.asc()))).all()
            )

        await engine.dispose()

    assert [(row.username, row.user_agent) for row in rows] == [
        ("omitted", None),
        ("explicit_none", None),
        ("empty_str", ""),
        ("over_limit", "U" * 512),
        ("normal_ua", "Mozilla/5.0 (Windows NT 10.0; Win64; x64)"),
    ]

    page = PageResult(items=rows, total=len(rows)).convert(LoginLogRespVO)
    assert [(item.username, item.user_agent) for item in page.items] == [
        ("omitted", None),
        ("explicit_none", None),
        ("empty_str", ""),
        ("over_limit", "U" * 512),
        ("normal_ua", "Mozilla/5.0 (Windows NT 10.0; Win64; x64)"),
    ]

    excel_rows = ConversionUtils.list_to_vo_list(rows, LoginLogRespVO)
    values = ConfigFactory.values()
    excel_writer = ExcelWriter(
        ExcelSettings.model_validate(values["config"]["models"]["excel"]),
        PageSettings.model_validate(values["page"]),
    )
    workbook_stream = await excel_writer.write(
        "登录日志", LoginLogRespVO, excel_rows, fields=["username", "user_agent"]
    )
    try:
        workbook = load_workbook(workbook_stream, read_only=True)
        try:
            exported_rows = list(workbook.active.iter_rows(values_only=True))[1:]
        finally:
            workbook.close()
    finally:
        workbook_stream.close()
    assert exported_rows == [
        ("omitted", None),
        ("explicit_none", None),
        ("empty_str", None),
        ("over_limit", "U" * 512),
        ("normal_ua", "Mozilla/5.0 (Windows NT 10.0; Win64; x64)"),
    ]


@pytest.mark.asyncio
async def test_mysql_login_log_ddl_supports_null_empty_truncated_and_normal_user_agent():
    """真 MySQL：使用发布的 system 建表脚本验证 system_login_log.user_agent 四类值写入与读回。"""
    if "DUSHAN_SYSTEM_RESOURCES" not in os.environ:
        pytest.skip("需要本轮独立 MySQL/Redis 资源清单 DUSHAN_SYSTEM_RESOURCES")

    sql_files = [_SQL_ROOT / "mysql/system/00_module_system.sql"]
    async with asyncio.timeout(60):
        with owned_mysql_database(
            resource_value=os.environ["DUSHAN_SYSTEM_RESOURCES"],
            default_prefix="login_ua_",
            purpose="login_log_nullable_ua",
            repo_root=_REPO_ROOT,
            sql_files=sql_files,
            include_redis_db=None,
        ) as (resources, db_name, connection):
            with connection.cursor() as cursor:
                cursor.execute(
                    "SELECT IS_NULLABLE, CHARACTER_MAXIMUM_LENGTH "
                    "FROM information_schema.columns "
                    "WHERE table_schema = %s AND table_name = 'system_login_log' "
                    "AND column_name = 'user_agent'",
                    (db_name,),
                )
                nullable_flag, max_len = cursor.fetchone()
            assert nullable_flag == "YES"
            assert max_len == 512

            url = f"mysql+aiomysql://root@127.0.0.1:{resources['mysql_port']}/{db_name}?charset=utf8mb4"
            engine = create_async_engine(url)
            bind_database_engine(engine.sync_engine, owned_mysql_checkout(resources, db_name))
            session_factory = async_sessionmaker(
                engine, class_=AsyncSession, expire_on_commit=False
            )
            try:
                async with session_factory() as session:
                    service = LoginLogServiceImpl()
                    service.login_log_mapper = SimpleNamespace(
                        insert=lambda row: _insert_row(session, row)
                    )
                    inputs = [
                        ("mysql_omitted", None, False),
                        ("mysql_none", None, True),
                        ("mysql_empty", "", True),
                        ("mysql_long", "M" * 600, True),
                        ("mysql_normal", "DushanDeskBase/0.1.0", True),
                    ]
                    for username, ua, explicit in inputs:
                        data = {
                            "log_type": LoginLogTypeEnum.LOGIN_USERNAME.code,
                            "trace_id": f"mysql-{username}",
                            "user_id": 2002,
                            "user_type": UserTypeEnum.ADMIN.code,
                            "username": username,
                            "result": LoggerLoginResultEnum.SUCCESS.code,
                            "user_ip": "127.0.0.1",
                        }
                        if explicit:
                            data["user_agent"] = ua
                        dto = LoginLogCreateReqDTO(**data)
                        await LoginLogServiceImpl.create_login_log.__wrapped__(service, dto)
                    await session.commit()
                    stored = list(
                        (
                            await session.scalars(select(LoginLogDO).order_by(LoginLogDO.id.asc()))
                        ).all()
                    )
            finally:
                await engine.dispose()

    assert [(row.username, row.user_agent) for row in stored] == [
        ("mysql_omitted", None),
        ("mysql_none", None),
        ("mysql_empty", ""),
        ("mysql_long", "M" * 512),
        ("mysql_normal", "DushanDeskBase/0.1.0"),
    ]
    vos = [LoginLogRespVO.model_validate(row) for row in stored]
    assert [(vo.username, vo.user_agent) for vo in vos] == [
        ("mysql_omitted", None),
        ("mysql_none", None),
        ("mysql_empty", ""),
        ("mysql_long", "M" * 512),
        ("mysql_normal", "DushanDeskBase/0.1.0"),
    ]


async def _insert_row(session: AsyncSession, entity: LoginLogDO) -> LoginLogDO:
    now = datetime.now(timezone.utc).replace(tzinfo=None)
    if entity.creator is None:
        entity.creator = ""
    if entity.updater is None:
        entity.updater = ""
    if entity.create_time is None:
        entity.create_time = now
    if entity.update_time is None:
        entity.update_time = now
    session.add(entity)
    await session.flush()
    return entity
