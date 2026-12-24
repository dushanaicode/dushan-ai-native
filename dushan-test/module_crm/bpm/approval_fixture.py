"""独立验证审批核心。测试入口与回调仅在该组用例中装配。"""

import sys
from dataclasses import replace
from datetime import UTC, datetime
from pathlib import Path
from uuid import uuid4

from fastapi import APIRouter, Depends, Query
from pydantic import ConfigDict, Field

from framework.common.contracts import SnowflakeIdInput
from framework.common.exception import ServiceException
from framework.common.schemas import BaseRequestVO
from framework.starter_database.public import SessionProvider
from framework.starter_di.public import DiDependency, Inject, service
from framework.starter_scanner.core.component_collector import ComponentCollector
from framework.starter_scanner.starter.scanner_starter import ScannerStarter
from framework.starter_security.public import SecurityRealm
from framework.starter_web.public import AccessLogPolicy, Result, RoutePolicy
from module_crm import router
from module_crm.controller.admin.bpm.vo.bpm_vo import RequestId
from module_crm.dal.mapper.customer.crm_customer_mapper import CrmCustomerMapper
from module_crm.dal.mapper.receivable.crm_receivable_mapper import CrmReceivableMapper
from module_crm.definitions.constants.error_code_constants import ErrorCodeConstants as Errors
from module_crm.service.bpm.bpm_access_service import LEDGER, SETTLE
from module_crm.service.bpm.contracts import (
    BpmApprovalService,
    CrmSettlementService,
    ReceivableSnapshot,
    Submitted,
)

BPM = "/admin-api/bpm"
CRM = "/admin-api/crm/receivable"
BIZ = "CRM_RECEIVABLE_SETTLE"
A, B, C, D, E, F, G = map(str, range(201, 208))
OWNER = "10100000010001"


@service(interface=CrmSettlementService)
class TestSettlement(CrmSettlementService):
    __test__ = False
    receipts: CrmReceivableMapper = Inject()
    customers: CrmCustomerMapper = Inject()

    async def lock_for_approval(self, receivable_id: int) -> ReceivableSnapshot:
        row = await self.receipts.lock(receivable_id)
        if row is None:
            raise ServiceException(Errors.RECEIVABLE_NOT_EXISTS)
        customer = await self.customers.select_by_id(row.customer_id)
        if customer is None:
            raise ServiceException(Errors.RECEIVABLE_NOT_EXISTS)
        return ReceivableSnapshot(
            row.id,
            row.customer_id,
            customer.name,
            row.entry_no,
            row.title,
            row.amount_fen,
            row.due_date,
            row.state,
            row.closed_at,
        )

    async def apply_approved(
        self, instance_id: int, expected_snapshot: ReceivableSnapshot
    ) -> datetime:
        actual = await self.lock_for_approval(expected_snapshot.id)
        if replace(actual, customer_name=expected_snapshot.customer_name) != expected_snapshot:
            raise ServiceException(Errors.RECEIVABLE_CHANGED)
        now = datetime.now(UTC).replace(tzinfo=None)
        if await self.receipts.close_open(actual.id, "RECEIVED", now) != 1:
            raise ServiceException(Errors.RECEIVABLE_CHANGED)
        return now


class Id(BaseRequestVO):
    model_config = ConfigDict(validate_by_name=False)

    id: SnowflakeIdInput


class Submit(Id):
    rule_version: int = Field(strict=True, ge=1)
    request_id: RequestId


entry = APIRouter(prefix=CRM)


async def close(receipts, snapshot, target):
    if snapshot.state == target:
        return
    if (
        snapshot.state != "OPEN"
        or await receipts.close_open(snapshot.id, target, datetime.now(UTC).replace(tzinfo=None))
        != 1
    ):
        raise ServiceException(Errors.STATE_CONFLICT)


@entry.put("/settle")
@RoutePolicy(realm=SecurityRealm.ACCOUNT, domain="admin", permissions=SETTLE)
@AccessLogPolicy(enabled=False)
async def settle(
    req: Id | Submit,
    db=Depends(DiDependency(SessionProvider)),
    crm=Depends(DiDependency(CrmSettlementService)),
    approval=Depends(DiDependency(BpmApprovalService)),
    receipts=Depends(DiDependency(CrmReceivableMapper)),
):
    async with db.transaction():
        snapshot = await crm.lock_for_approval(req.id)
        submission = (req.rule_version, req.request_id) if isinstance(req, Submit) else None
        result = await approval.submit_or_direct(snapshot, submission)
        if isinstance(result, Submitted):
            return Result.success(
                data={"instanceId": str(result.instance_id), "result": "SUBMITTED"}
            )
        await close(receipts, snapshot, "RECEIVED")
        return Result.success(data=True)


@entry.put("/void")
@RoutePolicy(
    realm=SecurityRealm.ACCOUNT, domain="admin", permissions=(*LEDGER, "crm:receivable:void")
)
@AccessLogPolicy(enabled=False)
async def void(
    req: Id,
    db=Depends(DiDependency(SessionProvider)),
    crm=Depends(DiDependency(CrmSettlementService)),
    approval=Depends(DiDependency(BpmApprovalService)),
    receipts=Depends(DiDependency(CrmReceivableMapper)),
):
    async with db.transaction():
        snapshot = await crm.lock_for_approval(req.id)
        await approval.require_no_pending(req.id)
        await close(receipts, snapshot, "VOID")
        return Result.success(data=True)


@entry.get("/page")
@RoutePolicy(realm=SecurityRealm.ACCOUNT, domain="admin", permissions=LEDGER)
@AccessLogPolicy(enabled=False)
async def context(req: Id = Query(), approval=Depends(DiDependency(BpmApprovalService))):
    enabled, version, active = await approval.page_context([req.id])
    return Result.success(
        data=(
            enabled,
            version,
            {
                str(rid): (str(iid) if iid is not None else None, visible)
                for rid, (iid, visible) in active.items()
            },
        )
    )


def install(patch, replace_entry=True):
    initialize = ScannerStarter.initialize

    def discover(settings, roots, modules):
        scan = initialize(settings, roots, modules)
        mock = ComponentCollector.definition(
            TestSettlement, sys.modules[__name__], "crm", Path(__file__)
        )
        definitions = tuple(
            d for d in scan.definitions if CrmSettlementService not in d.component.__bases__
        )
        return replace(scan, definitions=(*definitions, mock))

    patch.setattr(ScannerStarter, "initialize", staticmethod(discover))
    if replace_entry:
        patch.setattr(router, "routers", [entry, router.bpm_router])


def seed(conn):
    with conn.cursor() as cur:
        cur.execute(
            "INSERT INTO crm_customer(id,name,stage,version,creator,create_time,updater,update_time,deleted) VALUES(91,'审批样本','CUSTOMER',1,'test',UTC_TIMESTAMP(),'test',UTC_TIMESTAMP(),0)"
        )
        for uid in (A, B, C, D, E, F, G):
            cur.execute(
                """INSERT INTO system_users(id,username,nickname,password,status,dept_id,post_ids,credential_revision,authorization_revision,must_change_password,creator,create_time,updater,update_time,deleted)
                SELECT %s,%s,%s,password,1,%s,'[]',1,1,0,'test',UTC_TIMESTAMP(),'test',UTC_TIMESTAMP(),0 FROM system_users WHERE username='admin'""",
                (uid, "staff" + uid, "员工" + uid, 10100000020001 + int(uid) % 3),
            )
            cur.execute(
                """INSERT INTO system_role(id,name,code,sort,data_scope,data_scope_dept_ids,builtin,status,creator,create_time,updater,update_time,deleted)
            VALUES(%s,%s,%s,1,1,'[]',2,1,'test',UTC_TIMESTAMP(),'test',UTC_TIMESTAMP(),0)""",
                (uid, "角色" + uid, "role" + uid),
            )
            cur.execute(
                """INSERT INTO system_user_role(user_id,role_id,creator,create_time,updater,update_time,deleted) VALUES(%s,%s,'test',UTC_TIMESTAMP(),'test',UTC_TIMESTAMP(),0)""",
                (uid, uid),
            )
            grants = [
                10000000300001,
                10000000300101,
                10000000300102,
                10000000300109,
                10000000700001,
            ]
            if uid in (A, G):
                grants.extend(
                    [10000000300111, 10000000300112, 10000000700301, 10000000700302, 10000000700303]
                )
            if uid in (B, C, D, E, G):
                grants.extend(
                    [10000000700101, 10000000700102, 10000000700103, 10000000700201, 10000000700202]
                )
            if uid in (A, F, G):
                grants.extend([10000000700401, 10000000700402])
            if uid == G:
                grants.extend([10000000700501, 10000000700502, 10000000700503, 10000000700504])
            cur.executemany(
                """INSERT INTO system_role_menu(role_id,menu_id,creator,create_time,updater,update_time,deleted)
             VALUES(%s,%s,'test',UTC_TIMESTAMP(),'test',UTC_TIMESTAMP(),0)""",
                [(uid, menu) for menu in grants],
            )


def receipt(conn, amount=1_000_001):
    with conn.cursor() as cur:
        cur.execute(
            """INSERT INTO crm_receivable(customer_id,entry_no,title,amount_fen,due_date,state,creator,create_time,updater,update_time,deleted)
        VALUES (91,%s,'审批测试',%s,'2026-01-01','OPEN','test',UTC_TIMESTAMP(),'test',UTC_TIMESTAMP(),0)""",
            (str(uuid4()), amount),
        )
        return str(cur.lastrowid)


def rule(version, **changes):
    values = dict(
        bizType=BIZ,
        version=version,
        enabled=True,
        firstUserIds=[B, C],
        thresholdFen=1_000_000,
        secondUserIds=[D, E],
        ccUserIds=[F],
    )
    return {**values, **changes}


def submission(rid, version):
    return dict(id=rid, ruleVersion=version, requestId=str(uuid4()))


def ok(response):
    __tracebackhide__ = True
    body = response.json()
    assert response.status_code == 200 and body["code"] == 0, (
        response.request.url.path,
        response.status_code,
        body["code"],
    )
    return body["data"]


async def login(client, user, password):
    __tracebackhide__ = True
    data = ok(
        await client.post(
            "/admin-api/system/auth/login",
            json={"username": "admin" if user == OWNER else "staff" + user, "password": password},
        )
    )
    return {"Authorization": "Bearer " + data["accessToken"]}
