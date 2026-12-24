import asyncio
import importlib.util
import json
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
def trade_database():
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
        if name.split("/")[0] in {"system", "infra", "member", "product", "pay", "trade"}
    ]
    # 再导入一次交易种子，验证重复安装不会创建重复记录。
    sql_files.append(root / "dushan-backend/sql/mysql/trade/01_trade_data.sql")
    with owned_mysql_database(
        resource_value=os.environ["DUSHAN_SYSTEM_RESOURCES"],
        default_prefix="trade_",
        purpose="module_trade",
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
            cursor.execute(
                "INSERT INTO member_user(id,mobile,password,status,credential_revision,point,tag_ids,experience,creator,create_time,updater,update_time,deleted) VALUES(10100000010002,%s,%s,1,1,0,'[]',0,'system',UTC_TIMESTAMP(),'system',UTC_TIMESTAMP(),0)",
                ("13910000002", password_hash),
            )
            cursor.execute("""INSERT INTO system_role_menu(id,role_id,menu_id,creator,create_time,updater,update_time,deleted)
               SELECT id+900000000000,10100000040002,id,'system',UTC_TIMESTAMP(),'system',UTC_TIMESTAMP(),0
               FROM system_menu WHERE id BETWEEN 10000000800000 AND 10000000800199
               OR permission IN ('trade:refund:query','trade:refund:review','pay:order:query',
                                 'pay:refund:query','pay:refund:create')""")
            assert cursor.rowcount > 1
            cursor.execute(
                "SELECT status, version FROM pay_app WHERE app_code='TRADE' AND id=10800000020001"
            )
            assert cursor.fetchone() == (0, 1)
            contracts = Path(__file__).parent / "contracts"
            jobs = json.loads((contracts / "jobs.json").read_text("utf-8"))
            cursor.execute(
                "SELECT id,handler_name,cron_expression,status,max_instances,timeout_seconds,retry_count FROM infra_job WHERE handler_name IN ('trade.order.receive','trade.order.reconcile') ORDER BY id"
            )
            assert cursor.fetchall() == tuple(
                (int(job["id"]), job["key"], job["cron"], 1, 1, 300, 0) for job in jobs["jobs"]
            )
            menus = json.loads((contracts / "menus.json").read_text("utf-8"))
            cursor.execute(
                "SELECT id,parent_id,name,kind,sort,path,component,component_name,permission,status,data_permission FROM system_menu WHERE id BETWEEN 10000000800000 AND 10000000899999 OR id=10000000500305 ORDER BY id"
            )
            assert cursor.fetchall() == tuple(
                (
                    int(menu["id"]),
                    int(menu["parentId"]),
                    menu["name"],
                    menu["kind"],
                    menu["sort"],
                    menu["path"],
                    menu["component"],
                    menu["componentName"],
                    menu["permission"],
                    menu["status"],
                    menu["dataPermission"],
                )
                for menu in sorted(menus, key=lambda menu: int(menu["id"]))
            )
            cursor.execute(
                "UPDATE system_menu SET status=1 WHERE id=10000000500305 AND permission='pay:order:mock-pay' AND status=0"
            )
            assert cursor.rowcount == 1
        yield db, password


@pytest_asyncio.fixture(scope="module", loop_scope="module")
async def trade_app(trade_database, tmp_path_factory):
    """以真实七模块应用验证路由、鉴权与事务。"""
    from server.starter_server import StarterServer

    db, password = trade_database
    resources, name, _ = db
    values = ConfigFactory.values()
    folder = tmp_path_factory.mktemp("trade-config")
    values["modules"]["enabled"] = [
        "framework",
        "system",
        "infra",
        "member",
        "product",
        "pay",
        "trade",
    ]
    values["server"]["reload"] = False
    values["log"]["enable_file_overall"] = False
    values["log"]["console_level"] = "WARNING"
    models = values["config"]["models"]
    models["pay"] = json.loads(
        (Path(__file__).resolve().parents[1] / "module_pay/contracts/local-config.json").read_text(
            "utf-8"
        )
    )
    models["job"].update(enabled=True, owner_enabled=False)
    models["database"].update(
        enabled=True,
        health_check_enabled=False,
        id_strategy="snowflake",
        snowflake_machine_id=933,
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
