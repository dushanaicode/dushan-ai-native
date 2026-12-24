import configparser
import csv
import json
import re
from pathlib import Path

import pytest
import yaml

from fixtures.release_sql import RELEASE_SQL_FILES
from module_pay.definitions.constants.pay_permissions import PayPermissions
from module_pay.job.pay_notice_dispatch_job import PayNoticeDispatchJob
from module_pay.job.pay_order_sync_job import PayOrderSyncJob
from module_pay.job.pay_refund_sync_job import PayRefundSyncJob

pytestmark = pytest.mark.unit
ROOT = Path(__file__).parents[3]
SQL = ROOT / "dushan-backend/sql/mysql"
CONTRACTS = Path(__file__).parents[1] / "contracts"


def rows(path):
    for line in path.read_text("utf-8").splitlines():
        if line.startswith("("):
            yield next(csv.reader([line[1:-2]], quotechar="'", skipinitialspace=True))


def test_pay_seed_matches_owner_menu_and_registered_jobs():
    menus = json.loads((CONTRACTS / "menus.json").read_text("utf-8"))
    actual = list(rows(SQL / "pay/03_system_menu_data_pay.sql"))
    assert len(menus) == len(actual) == 27
    ids = {row["id"] for row in menus}
    assert len(ids) == 27
    for other in SQL.glob("*/*_data*.sql"):
        if other.parent.name != "pay":
            # 交易脚本的注释标明模拟按钮归支付安装，只检查实际 SQL。
            sql = re.sub(r"^--.*$", "", other.read_text("utf-8"), flags=re.MULTILINE)
            assert not ids.intersection(re.findall(r"\b\d{14}\b", sql))
    for menu, row in zip(menus, actual, strict=True):
        assert menu == dict(
            id=row[0],
            name=row[1],
            permission=row[2],
            parentId=row[4],
            path=row[5],
            component=row[7],
            componentName=row[8],
            kind=row[18],
        )
        assert row[9] == (
            "0"
            if row[2] in (PayPermissions.DEMO_ORDER_MOCK_PAY, PayPermissions.ORDER_MOCK_PAY)
            else "1"
        )
        assert row[10] == "1"
    assert [r["path"] for r in menus if r["kind"] == "group"] == ["/pay"]
    pages = [r for r in menus if r["kind"] == "page"]
    assert [r["componentName"] for r in pages] == [
        "PayApp",
        "PayChannel",
        "PayOrder",
        "PayRefund",
        "PayNotice",
        "PayDemoOrder",
    ]
    assert all(
        r["component"] == "pay/" + r["path"] + "/index" and not r["permission"] for r in pages
    )
    actions = [r for r in menus if r["kind"] == "action"]
    assert all(not r["path"] and not r["component"] and r["permission"] for r in actions)
    assert {row["permission"] for row in actions} == {
        v for k, v in PayPermissions.__dict__.items() if k.isupper()
    }
    script = (CONTRACTS / "dev-activation.sql").read_text("utf-8")
    enabled = re.findall(r"WHERE id = (\d+) AND permission = '([^']+)' AND status = 0;", script)
    assert sorted(enabled) == sorted((row[0], row[2]) for row in actual if row[9] == "0")
    source = SQL / "pay/01_pay_data.sql"
    app, *jobs = list(rows(source))
    assert (app[1], app[3], app[4]) == ("DEMO", "0", "1")
    handlers = (PayOrderSyncJob, PayRefundSyncJob, PayNoticeDispatchJob)
    for job, handler in zip(jobs, handlers, strict=True):
        declaration = handler.__job__
        assert job[3] == declaration.key == declaration.capability
        assert declaration.source == "module_pay"
        assert job[2] == "1" and job[5] == "* * * * *" and job[17] == "1"
        assert job[4] == job[14] == "{}"
        assert declaration.parameters.model_validate_json(job[14]).model_dump() == {}
    assert "pay_channel" not in source.read_text("utf-8")
    assert "system_role_menu" not in (SQL / "pay/03_system_menu_data_pay.sql").read_text("utf-8")


def test_pay_shard_and_initialization_list_match_release():
    config = configparser.ConfigParser()
    config.read(ROOT / "dushan-test/pytest.ini", encoding="utf-8")
    suites = config["pytest"]["testpaths"].split()
    jobs = yaml.safe_load((ROOT / ".github/workflows/ci.yml").read_text("utf-8"))["jobs"]
    assert jobs["backend"]["strategy"]["matrix"]["suite"] == suites
    assert suites.count("module_pay") == 1
    sources = re.findall(
        r"^SOURCE dushan-backend/sql/mysql/(.+\.sql)$",
        (ROOT / "AGENTS.md").read_text("utf-8"),
        re.MULTILINE,
    )
    assert len(sources) == 30
    assert sources == list(RELEASE_SQL_FILES)
    assert set(sources) == {f.relative_to(SQL).as_posix() for f in SQL.rglob("*.sql")}
