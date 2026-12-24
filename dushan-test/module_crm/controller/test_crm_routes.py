import re
import subprocess
import sys
from pathlib import Path
from types import SimpleNamespace

import pytest
from fastapi import FastAPI
from fastapi.routing import APIRoute
from pydantic import ValidationError

from framework.starter_security.integration.security_access import SecurityAccess
from framework.starter_security.public import SecurityRealm
from framework.starter_web.public import AccessLogPolicy, RoutePolicy
from framework.starter_web.routing.route_registrar import RouteRegistrar
from framework.starter_web.routing.router_registration import RouterRegistration
from module_crm.controller.admin.customer.vo.crm_customer_create_req_vo import (
    CrmCustomerCreateReqVO,
)
from module_crm.controller.admin.follow_up.vo.crm_follow_up_create_req_vo import (
    CrmFollowUpCreateReqVO,
)
from module_crm.controller.admin.receivable.vo.crm_receivable_create_req_vo import (
    CrmReceivableCreateReqVO,
)
from module_crm.router import routers


def test_routes_match_menu_and_admin_grants():
    app = FastAPI()
    guard = SecurityAccess(service=SimpleNamespace(validate_policy=lambda *_: None))
    registrar = RouteRegistrar(app, access_provider=guard)
    registrar.policy_validator = guard.validate_policy
    for router in routers:
        registrar.include(RouterRegistration(router=router))
    registrar.seal()
    routes = [r for r in app.routes if isinstance(r, APIRoute)]
    expected = {}
    for area, actions in {
        "customer": "get page create update convert",
        "contact": "create update",
        "follow-up": "page create",
        "receivable": "page create settle void",
    }.items():
        for action in actions.split():
            method = "GET" if action in {"get", "page"} else "POST" if action == "create" else "PUT"
            grants = ["crm:customer:query"]
            if area == "receivable":
                grants.append("crm:receivable:query")
            if method != "GET":
                grants.append(f"crm:{area}:{action}")
            expected[method, f"/admin-api/crm/{area}/{action}"] = RoutePolicy(
                realm=SecurityRealm.ACCOUNT,
                domain="admin",
                permissions=tuple(grants),
                permission_mode="all",
            )
    ledger = ("crm:customer:query", "crm:receivable:query")
    for path, grants in {
        "rule/get": ("bpm:rule:query",),
        "rule/update": ("bpm:rule:query", "bpm:rule:update"),
        "task/todo-page": (*ledger, "bpm:task:todo"),
        "task/done-page": (*ledger, "bpm:task:done"),
        "instance/my-page": (*ledger, "bpm:instance:query"),
        "cc/my-page": (*ledger, "bpm:cc:query"),
        "instance/get": ledger,
        "task/approve": (*ledger, "bpm:task:todo", "bpm:task:handle"),
        "task/reject": (*ledger, "bpm:task:todo", "bpm:task:handle"),
        "instance/withdraw": (*ledger, "bpm:instance:query", "bpm:instance:withdraw"),
        "instance/terminate": ("bpm:rule:query", *ledger, "bpm:instance:terminate"),
    }.items():
        method = "GET" if path.endswith(("page", "get")) else "PUT"
        expected[method, f"/admin-api/bpm/{path}"] = RoutePolicy(
            realm=SecurityRealm.ACCOUNT,
            domain="admin",
            permissions=grants,
            permission_mode="all",
            roles=("super_admin",) if path == "instance/terminate" else (),
        )
    assert len(routes) == len(expected) == 24
    assert all(
        getattr(r.endpoint, AccessLogPolicy.ATTRIBUTE) == AccessLogPolicy(enabled=False)
        for r in routes
        if r.path.startswith("/admin-api/bpm/")
    )
    assert {
        (m, r.path): getattr(r.endpoint, RoutePolicy.ATTRIBUTE) for r in routes for m in r.methods
    } == expected
    root = Path(__file__).resolve().parents[3]
    sql = root / "dushan-backend/sql/mysql"
    seed = (sql / "crm/03_system_menu_data_crm.sql").read_text("utf-8")
    ids = re.findall(r"^\((\d+),", seed, re.M)
    assert list(map(int, ids)) == [
        10000000300001,
        *range(10000000300101, 10000000300113),
        10000000700001,
        *range(10000000700101, 10000000700104),
        *range(10000000700201, 10000000700203),
        *range(10000000700301, 10000000700304),
        *range(10000000700401, 10000000700403),
        *range(10000000700501, 10000000700505),
    ]
    for other in sql.glob("*/*menu*.sql"):
        if other.parent.name != "crm":
            assert not set(ids).intersection(
                re.findall(r"^\((\d+),", other.read_text("utf-8"), re.M)
            )
    assert seed.count("'group'") == 2
    assert seed.count("'page'") == 6
    assert seed.count("'action'") == 20
    assert "'crm/customer/index', 'CrmCustomer'" in seed
    assert (root / "dushan-frontend/apps/web-ele/src/views/crm/customer/index.vue").is_file()
    codes = re.findall(r"'(crm:[^']+)'", seed)
    assert len(codes) == len(set(codes)) == 11
    bpm = re.findall(r"'(bpm:[^']+)'", seed)
    assert len(bpm) == len(set(bpm)) == 9
    assert set(codes + bpm) == {code for policy in expected.values() for code in policy.permissions}


@pytest.mark.parametrize(
    "fields",
    [
        {},
        {"nextFollowDate": "2025-02-29"},
        {"nextFollowDate": "2026-1-01"},
        {"nextFollowDate": 0},
        {"nextFollowDate": "2026-01-01T00:00:00"},
        {"nextFollowDate": None, "version": True},
        {"nextFollowDate": None, "content": "  "},
        {"nextFollowDate": None, "customerId": 1},
    ],
)
def test_follow_up_requires_explicit_date_or_null(fields):
    data = {"customerId": "1", "content": "ok", "version": 1}
    with pytest.raises(ValidationError):
        CrmFollowUpCreateReqVO.model_validate(data | fields)
    assert (
        CrmFollowUpCreateReqVO.model_validate(data | {"nextFollowDate": None}).next_follow_date
        is None
    )


@pytest.mark.parametrize("amount", [0, -1, 10_000_000_000, 1.001, 1.0, True, "12850"])
def test_strict_fen(amount):
    data = {"customerId": "1", "entryNo": "x", "title": "a", "dueDate": "2026-12-20"}
    with pytest.raises(ValidationError):
        CrmReceivableCreateReqVO.model_validate(data | {"amountFen": amount})
    for valid in (1, 12850, 9_999_999_999):
        assert (
            CrmReceivableCreateReqVO.model_validate(data | {"amountFen": valid}).amount_fen == valid
        )


@pytest.mark.parametrize(
    "fields",
    [
        {"name": " "},
        {"stage": "CUSTOMER"},
        {"creator": "1"},
        {"memberId": "1"},
        {"version": 1},
        {"nextFollowDate": None},
    ],
)
def test_create_rejects_blank_or_server_fields(fields):
    with pytest.raises(ValidationError):
        CrmCustomerCreateReqVO.model_validate({"name": "归档"} | fields)


def test_disabled_crm_is_not_imported_or_published():
    backend = Path(__file__).resolve().parents[3] / "dushan-backend"
    subprocess.run(
        [
            sys.executable,
            "-B",
            "-c",
            """
import sys
from pathlib import Path
import yaml
from framework.starter_module.config.module_settings import ModuleSettings
from framework.starter_module.core.module_loader import ModuleLoader
from server.routing.module_router_loader import ModuleRouterLoader
config=yaml.safe_load(Path('application.yaml').read_text('utf-8'))['modules']
assert 'module_crm' in config['packages'] and config['enabled']==['framework']
config['enabled']=['framework','system','infra','member']
modules=ModuleLoader.load(ModuleSettings.model_validate(config))
paths={r.router.prefix for r in ModuleRouterLoader.registrations(modules)}
assert '/admin-api/member' in paths and '/admin-api/crm' not in paths and '/admin-api/bpm' not in paths
assert 'module_crm' not in sys.modules
""",
        ],
        cwd=backend,
        check=True,
        timeout=45,
    )
