import asyncio
from datetime import UTC, datetime
from unittest.mock import AsyncMock

import pytest
import pytest_asyncio
from httpx import ASGITransport, AsyncClient

from framework.common.dates import DateUtils
from framework.common.exception import ServiceException
from framework.starter_database.public import SessionProvider
from framework.starter_di.public import ApplicationContext
from framework.starter_security.public import SecurityErrorCodes
from module_crm.dal.mapper.customer.crm_customer_mapper import CrmCustomerMapper
from module_crm.definitions.constants.error_code_constants import ErrorCodeConstants as Errors
from module_crm.service.bpm.contracts import (
    BpmApprovalService,
    CrmSettlementService,
    Direct,
    Submitted,
)
from module_crm.service.receivable.crm_receivable_service_impl import CrmReceivableServiceImpl
from module_system.api.permission.permission_api import PermissionApi

pytestmark = pytest.mark.asyncio(loop_scope="module")
ROOT = "/admin-api/crm"


def ok(response):
    body = response.json()
    assert body["code"] == 0, body["code"]
    return body["data"]


async def login(client, password, username):
    __tracebackhide__ = True
    result = ok(
        await client.post(
            "/admin-api/system/auth/login", json={"username": username, "password": password}
        )
    )
    return {"Authorization": "Bearer " + result["accessToken"]}


@pytest_asyncio.fixture(loop_scope="module")
async def owner(crm_app):
    app, password = crm_app
    async with AsyncClient(
        transport=ASGITransport(app=app), base_url="http://testserver"
    ) as client:
        client.headers.update(await login(client, password, "admin"))
        yield client


async def detail(client, customer_id):
    return ok(await client.get(ROOT + "/customer/get", params={"id": customer_id}))


async def new(client, name):
    return ok(await client.post(ROOT + "/customer/create", json={"name": name}))


async def test_convert_contacts_and_versioned_schedule(owner, monkeypatch):
    # UTC 仍在前一天，业务日已经跨过午夜。
    monkeypatch.setattr(
        DateUtils, "now", lambda self: self.to_timezone(datetime(2026, 6, 10, 16, 1, tzinfo=UTC))
    )
    cid = await new(owner, "青禾")
    other = await new(owner, "青禾")
    assert isinstance(cid, str) and cid != other
    for v in (1, 2):
        contact = ok(
            await owner.post(
                ROOT + "/contact/create",
                json={"customerId": cid, "version": v, "name": str(v), "contactMethod": "wx"},
            )
        )
    data = {"customerId": other, "id": contact, "version": 1, "name": "错挂", "contactMethod": "wx"}
    assert (await owner.put(ROOT + "/contact/update", json=data)).json()[
        "code"
    ] == Errors.CONTACT_NOT_EXISTS.code
    assert (await detail(owner, other))["version"] == 1
    ok(
        await owner.put(
            ROOT + "/contact/update",
            json=data | {"customerId": cid, "version": 3, "name": "第二人"},
        )
    )
    req = {"customerId": cid, "content": "寄样", "version": 4, "nextFollowDate": "2026-06-10"}
    ok(await owner.post(ROOT + "/follow-up/create", json=req))
    before = await detail(owner, cid)
    assert before["due"] == "overdue" and [x["name"] for x in before["contacts"]] == ["1", "第二人"]
    convert = {"id": cid, "version": 5}
    attempts = await asyncio.gather(
        *(owner.put(ROOT + "/customer/convert", json=convert) for _ in range(2))
    )
    assert sorted(r.json()["code"] for r in attempts) == [0, Errors.VERSION_CONFLICT.code]
    after = await detail(owner, cid)
    assert after == before | {
        "stage": "CUSTOMER",
        "version": 6,
        "convertedAt": after["convertedAt"],
    }
    assert after["convertedAt"]
    assert (await owner.put(ROOT + "/customer/convert", json={"id": cid, "version": 6})).json()[
        "code"
    ] == Errors.ALREADY_CONVERTED.code
    assert (await detail(owner, cid)) == after

    async def schedule(v, day):
        return await owner.post(
            ROOT + "/follow-up/create", json=req | {"version": v, "nextFollowDate": day}
        )

    attempts = await asyncio.gather(*(schedule(6, "2026-06-11") for _ in range(2)))
    assert sorted(r.json()["code"] for r in attempts) == [0, Errors.VERSION_CONFLICT.code]

    async def due(key, page=1):
        return ok(
            await owner.get(
                ROOT + "/customer/page",
                params={"due": key, "pageSize": 1, "page": page, "name": "青禾"},
            )
        )

    assert (await due("overdue"))["total"] == 0
    assert (await due("pending"))["items"][0]["due"] == "today"
    ok(
        await owner.post(
            ROOT + "/follow-up/create",
            json=req | {"customerId": other, "version": 1, "nextFollowDate": "2026-06-11"},
        )
    )
    assert [(await due("today", i))["items"][0]["id"] for i in (1, 2)] == [cid, other]
    ok(await schedule(7, "2026-06-12"))
    assert (await due("future"))["items"][0]["id"] == cid
    assert (await due("pending"))["total"] == 1
    ok(await schedule(8, None))
    assert (await due("future"))["total"] == 0
    history = ok(await owner.get(ROOT + "/follow-up/page", params={"customerId": cid}))
    assert history["total"] == 4 and history["items"][0]["nextFollowDate"] is None


async def test_second_write_rolls_back(owner, monkeypatch):
    cid = await new(owner, "回滚")

    async def fail(*args, **kwargs):
        raise RuntimeError("injected")

    monkeypatch.setattr(CrmCustomerMapper, "update_by_condition", fail)
    response = await owner.post(
        ROOT + "/follow-up/create",
        json={"customerId": cid, "version": 1, "content": "a", "nextFollowDate": "2026-01-01"},
    )
    assert response.json()["code"] != 0
    assert (await detail(owner, cid))["version"] == 1
    assert ok(await owner.get(ROOT + "/follow-up/page", params={"customerId": cid}))["total"] == 0


async def test_receivable_replay_and_terminal_races(owner):
    cid = await new(owner, "收款")
    body = {
        "customerId": cid,
        "title": "尾款",
        "entryNo": "same",
        "amountFen": 12850,
        "dueDate": "2025-12-10",
    }

    async def register(**changes):
        return await owner.post(ROOT + "/receivable/create", json=body | changes)

    assert (await register()).json()["code"] == Errors.CUSTOMER_REQUIRED.code
    ok(await owner.put(ROOT + "/customer/convert", json={"id": cid, "version": 1}))
    first, second = await asyncio.gather(register(), register())
    item = ok(first)
    assert item == ok(second)
    assert (await register(amountFen=1)).json()["code"] == Errors.ENTRY_CONFLICT.code

    async def page(**params):
        return ok(await owner.get(ROOT + "/receivable/page", params=params))

    opened = await page(state="OPEN", customerId=cid)
    assert opened["total"] == 1
    row = opened["items"][0]
    assert not row["approvalEnabled"] and row["approvalRuleVersion"] == 1
    assert not row["approving"] and row["approvalInstanceId"] is None and not row["canViewApproval"]
    stale = {"id": item, "requestId": "1177e498-13df-43e8-8153-21d7254cc15b", "ruleVersion": 1}
    assert (await owner.put(ROOT + "/receivable/settle", json=stale)).json()[
        "code"
    ] == Errors.RULE_CHANGED.code
    assert await page(state="OPEN", customerId=cid) == opened

    async def close(key, id_):
        return await owner.put(ROOT + "/receivable/" + key, json={"id": id_})

    assert ok(await close("settle", item)) is True
    received = (await page(entryNo="same"))["items"][0]
    assert received["closedAt"] and not received["overdue"] and received["amountFen"] == 12850
    assert ok(await register()) == item
    assert ok(await close("settle", item)) is True
    assert (await page(entryNo="same"))["items"] == [received]
    assert (await close("void", item)).json()["code"] == Errors.STATE_CONFLICT.code
    second_id = ok(await register(entryNo="race", amountFen=1))
    results = await asyncio.gather(close("settle", second_id), close("void", second_id))
    assert sorted(r.json()["code"] for r in results) == [0, Errors.STATE_CONFLICT.code]
    assert (await page(state="OPEN", customerId=cid))["total"] == 0
    void_id = ok(await register(entryNo="void-replay"))
    assert ok(await close("void", void_id)) is True
    voided = await page(entryNo="void-replay")
    assert ok(await close("void", void_id)) is True
    assert await page(entryNo="void-replay") == voided
    assert (await close("settle", void_id)).json()["code"] == Errors.STATE_CONFLICT.code


async def test_submit_does_not_close_and_pending_survives_disable(owner, monkeypatch):
    cid = await new(owner, "审批")
    ok(await owner.put(ROOT + "/customer/convert", json={"id": cid, "version": 1}))
    entry = {
        "customerId": cid,
        "title": "合同款",
        "entryNo": "approval",
        "amountFen": 1000001,
        "dueDate": "2025-12-10",
    }
    item = ok(await owner.post(ROOT + "/receivable/create", json=entry))
    request_id = "1177e498-13df-43e8-8153-21d7254cc15b"
    data = {"id": item, "requestId": request_id, "ruleVersion": 3}
    approvals = AsyncMock(spec=BpmApprovalService)
    monkeypatch.setattr(CrmReceivableServiceImpl, "approvals", approvals)

    async def submit(snapshot, submission):
        assert ApplicationContext.lookup(SessionProvider).in_transaction()
        assert snapshot.id == int(item) and snapshot.customer_name == "审批"
        assert snapshot.amount_fen == 1000001 and snapshot.state == "OPEN"
        assert submission == (3, request_id)
        return Submitted(701)

    approvals.submit_or_direct.side_effect = submit
    path = ROOT + "/receivable/"
    response = await owner.put(path + "settle", json=data, headers={"Accept-Language": "zh-CN"})
    assert response.json()["message"] == "已提交审批"
    assert ok(response) == {
        "result": "SUBMITTED",
        "instanceId": "701",
    }
    approvals.submit_or_direct.side_effect = ServiceException(Errors.ALREADY_RUNNING)
    approvals.require_no_pending.side_effect = ServiceException(Errors.ALREADY_RUNNING)
    for action, body in (("settle", data), ("settle", {"id": item}), ("void", {"id": item})):
        assert (await owner.put(path + action, json=body)).json()[
            "code"
        ] == Errors.ALREADY_RUNNING.code
    approvals.require_no_pending.assert_awaited_once_with(int(item))

    for visible, can_view in ((701, True), (701, False), (None, False)):
        approvals.page_context.return_value = False, 4, {int(item): (visible, can_view)}
        page = ok(await owner.get(path + "page", params={"customerId": cid, "state": "OPEN"}))
        approvals.page_context.assert_awaited_with({int(item)})
        assert page["total"] == 1
        row = page["items"][0]
        assert row["closedAt"] is None and row["overdue"] and row["approving"]
        assert not row["approvalEnabled"] and row["approvalRuleVersion"] == 4
        assert row["approvalInstanceId"] == (None if visible is None else "701")
        assert row["canViewApproval"] is can_view

    # 等待应收锁期间发生撤权，即便审批服务允许直办，也不能关单。
    with monkeypatch.context() as patch:
        permissions = AsyncMock(spec=PermissionApi)
        permissions.current_revision.return_value = 7
        permissions.lock_current_revision.return_value = 8
        permissions.get_user_permission_codes.return_value = {
            "crm:customer:query",
            "crm:receivable:query",
            "crm:receivable:settle",
        }
        patch.setattr(CrmReceivableServiceImpl, "permissions", permissions)
        approvals.submit_or_direct.side_effect = None
        approvals.submit_or_direct.return_value = Direct()
        changed = await owner.put(path + "settle", json={"id": item})
        assert changed.json()["code"] == Errors.AUTH_CHANGED.code
        permissions.current_revision.assert_awaited_once_with()
        permissions.lock_current_revision.assert_awaited_once_with()

    # 在真实事务里模拟末步标收后写入失败，原单不能提前生效。
    async def fail_after_close(snapshot, submission):
        callback = ApplicationContext.lookup(CrmSettlementService)
        await callback.apply_approved(701, snapshot)
        raise ServiceException(Errors.AUTH_CHANGED)

    approvals.submit_or_direct.side_effect = fail_after_close
    assert (await owner.put(path + "settle", json=data)).json()["code"] == Errors.AUTH_CHANGED.code
    row = ok(await owner.get(path + "page", params={"entryNo": entry["entryNo"]}))["items"][0]
    assert row["state"] == "OPEN" and row["closedAt"] is None


async def test_identity_authorization_and_revocation(crm_app, owner):
    app, password = crm_app
    async with AsyncClient(
        transport=ASGITransport(app=app), base_url="http://testserver"
    ) as employee:
        assert (await employee.get(ROOT + "/customer/page")).json()[
            "code"
        ] == SecurityErrorCodes.MISSING.code
        member = ok(
            await employee.post(
                "/app-api/member/auth/login", json={"mobile": "13910000001", "password": password}
            )
        )
        assert member["userId"] == "10100000010001"
        assert (
            await employee.get(
                ROOT + "/customer/page",
                headers={"Authorization": "Bearer " + member["accessToken"]},
            )
        ).json()["code"] == SecurityErrorCodes.INVALID.code
        employee.headers.update(await login(employee, password, "dushan"))
        assert (await employee.get(ROOT + "/customer/page")).json()[
            "code"
        ] == SecurityErrorCodes.DENIED.code
        cid = await new(owner, "授权")
        auth = "/admin-api/system/permission/"

        async def grant(ids):
            data = ok(
                await owner.get(auth + "list-role-menus", params={"roleId": "10100000040002"})
            )
            data["menuIds"] = ids
            ok(await owner.post(auth + "assign-role-menu", json=data))

        read_only = ["10000000300001", "10000000300101", "10000000300102"]
        await grant(read_only)
        assert "contacts" in await detail(employee, cid)
        assert (await employee.get(ROOT + "/receivable/page")).json()[
            "code"
        ] == SecurityErrorCodes.DENIED.code

        async def follow(version):
            return await employee.post(
                ROOT + "/follow-up/create",
                json={
                    "customerId": cid,
                    "version": version,
                    "content": "note",
                    "nextFollowDate": None,
                },
            )

        assert (await follow(1)).json()["code"] == SecurityErrorCodes.DENIED.code
        await grant([*read_only, "10000000300108"])
        ok(await follow(1))
        await grant(read_only)
        assert (await follow(2)).json()["code"] == SecurityErrorCodes.DENIED.code
        assert (await detail(owner, cid))["version"] == 2
