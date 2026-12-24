import asyncio
import importlib.util
import os
import secrets
from pathlib import Path
from uuid import uuid4

import bcrypt
import pytest
import pytest_asyncio
import yaml

from fixtures.config_factory import ConfigFactory
from fixtures.database_fixtures import bind_application_database, owned_mysql_checkout
from fixtures.resource_ownership import owned_mysql_database


@pytest.fixture(scope="module")
def product_database():
    """用发布 SQL 建私有库；同号会员与员工共用数值 ID 验证安全域隔离。"""
    if "DUSHAN_SYSTEM_RESOURCES" not in os.environ:
        pytest.skip("需要独立 MySQL/Redis 资源清单 DUSHAN_SYSTEM_RESOURCES")
    root = Path(__file__).resolve().parents[2]
    spec = importlib.util.spec_from_file_location(
        "docker_prepare_product", root / "docker/prepare.py"
    )
    assert spec is not None and spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    prepare = module.Prepare
    sql_files = [
        root / "dushan-backend/sql/mysql" / name
        for name in prepare.REQUIRED_SQL_FILES
        if name.split("/")[0] in {"system", "infra", "member", "product"}
    ]
    with owned_mysql_database(
        resource_value=os.environ["DUSHAN_SYSTEM_RESOURCES"],
        default_prefix="product_",
        purpose="module_product",
        repo_root=root,
        sql_files=sql_files,
        include_redis_db=0,
    ) as db:
        password = "Aa9!" + secrets.token_urlsafe(12)
        password_hash = bcrypt.hashpw(password.encode(), bcrypt.gensalt(rounds=12)).decode()
        prepare.apply_bootstrap(
            db[2],
            dialect="mysql",
            admin_password_hash=password_hash,
            default_client_secret=prepare.generate_client_secret(),
            member_client_secret=prepare.generate_client_secret(),
            origin="http://127.0.0.1",
        )
        with db[2].cursor() as cursor:
            cursor.execute(
                "UPDATE system_users SET password=%s,status=1,must_change_password=0 WHERE username IN ('admin','dushan','demo')",
                (password_hash,),
            )
            cursor.execute(
                "INSERT INTO member_user(id,mobile,password,status,credential_revision,point,tag_ids,experience,creator,create_time,updater,update_time,deleted) "
                "VALUES(10100000010001,%s,%s,1,1,0,'[]',0,'system',UTC_TIMESTAMP(),'system',UTC_TIMESTAMP(),0)",
                ("13910000001", password_hash),
            )
        yield db, password


@pytest_asyncio.fixture(scope="module", loop_scope="module")
async def product_app(product_database, tmp_path_factory):
    """以真实五模块应用验证路由、鉴权与事务。"""
    from server.starter_server import StarterServer

    db, password = product_database
    resources, name, _ = db
    values = ConfigFactory.values()
    folder = tmp_path_factory.mktemp("product-config")
    values["modules"]["enabled"] = ["framework", "system", "infra", "member", "product"]
    values["server"]["reload"] = False
    values["log"]["enable_file_overall"] = False
    values["log"]["console_level"] = "WARNING"
    models = values["config"]["models"]
    models["database"].update(
        enabled=True,
        health_check_enabled=False,
        id_strategy="snowflake",
        snowflake_machine_id=917,
        sources=[
            dict(
                name="primary",
                url=f"mysql+aiomysql://root@127.0.0.1:{resources['mysql_port']}/{name}?charset=utf8mb4",
                role="primary",
                weight=100,
                pool=None,
                tls=None,
            )
        ],
    )
    models["cache"].update(enabled=True, host="127.0.0.1", port=resources["redis_port"])
    models["security"].update(enabled=True, permission_cache_enabled=True, bizlog_enabled=True)
    values["expression"]["enabled"] = True
    models["data_permission"].update(enabled=True, cache_enabled=True)
    models["protection"].update(enabled=True)
    models["system"].update(
        workload_credential=uuid4().hex + uuid4().hex,
        message_signing_key=uuid4().hex + uuid4().hex,
        sms_callback_token=uuid4().hex + uuid4().hex,
        refresh_cookie_secure=False,
        allowed_origins=["http://testserver"],
    )
    models["member_auth"].update(refresh_cookie_secure=False)
    (folder / "application.yaml").write_text(
        yaml.safe_dump(values, allow_unicode=True), encoding="utf-8"
    )
    app = StarterServer.create_app(base_dir=folder, app_env="dev", environ={})
    bind_application_database(app, owned_mysql_checkout(resources, name))
    async with app.router.lifespan_context(app):
        app.state.startup_loop = asyncio.get_running_loop()
        yield app, password
