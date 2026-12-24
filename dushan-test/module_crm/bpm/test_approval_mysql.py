import asyncio
from contextlib import contextmanager

import pytest
import pytest_asyncio
from approval_fixture import (
    BIZ,
    BPM,
    CRM,
    OWNER,
    A,
    B,
    C,
    D,
    E,
    F,
    G,
    TestSettlement,
    install,
    login,
    ok,
    receipt,
    rule,
    seed,
    submission,
)
from httpx import ASGITransport, AsyncClient

from module_crm.definitions.constants.error_code_constants import ErrorCodeConstants as Errors

pytestmark = pytest.mark.asyncio(loop_scope="module")


@pytest.fixture(scope="module", autouse=True)
def setup_approval(crm_database):
    seed(crm_database[0][2])
    with pytest.MonkeyPatch.context() as patch:
        install(patch)
        yield


class Cases:
    def __init__(self, client, headers, conn):
        self.client = client
        self.headers = headers
        self.conn = conn

    def sql(self, stmt, *args):
        with self.conn.cursor() as cur:
            cur.execute(stmt, args)
            return cur.fetchall()

    def one(self, stmt, *args):
        (row,) = self.sql(stmt, *args)
        return row

    def bill(self, amount=1_000_001):
        return receipt(self.conn, amount)

    def state(self, rid):
        return self.one("SELECT state,closed_at FROM crm_receivable WHERE id=%s", rid)

    def tasks(self, iid):
        return {
            str(uid): status
            for uid, status in self.sql(
                "SELECT assignee_id,status FROM crm_bpm_task WHERE instance_id=%s", iid
            )
        }

    def task(self, iid, uid):
        return str(
            self.one(
                "SELECT id FROM crm_bpm_task WHERE instance_id=%s AND assignee_id=%s", iid, uid
            )[0]
        )

    def count(self, table):
        return self.one(f"SELECT COUNT(*) FROM {table}")[0]

    def inbox(self):
        return [
            str(row[0])
            for row in self.sql(
                "SELECT user_id FROM system_notification_message WHERE user_type=2 ORDER BY id"
            )
        ]

    async def put(self, user, path, body):
        return await self.client.put(path, json=body, headers=self.headers[user])

    async def get(self, user, path, **params):
        return await self.client.get(BPM + path, params=params, headers=self.headers[user])

    async def save(self, **changes):
        version = ok(await self.get(OWNER, "/rule/get", bizType=BIZ))["version"]
        data = ok(await self.put(OWNER, BPM + "/rule/update", rule(version, **changes)))
        assert data == rule(version + 1, **changes)
        return data["version"]

    async def submit(self, rid, version):
        req = submission(rid, version)
        result = ok(await self.put(A, CRM + "/settle", req))
        assert result["result"] == "SUBMITTED"
        return result["instanceId"]

    async def decide(self, user, iid, action="approve", opinion=None):
        return await self.put(
            user, BPM + "/task/" + action, {"taskId": self.task(iid, user), "opinion": opinion}
        )

    async def detail(self, user, iid):
        return await self.get(user, "/instance/get", instanceId=iid)

    async def withdraw(self, iid):
        return await self.put(A, BPM + "/instance/withdraw", {"instanceId": iid})

    async def terminate(self, iid, user=OWNER):
        return await self.put(
            user, BPM + "/instance/terminate", {"instanceId": iid, "reason": " 人员已停用 "}
        )


@pytest_asyncio.fixture(scope="module", loop_scope="module")
async def client(crm_app, crm_database):
    app, password = crm_app
    async with AsyncClient(
        transport=ASGITransport(app=app), base_url="http://testserver"
    ) as session:
        headers = {
            user: await login(session, user, password) for user in (OWNER, A, B, C, D, E, F, G)
        }
        yield Cases(session, headers, crm_database[0][2])


def error(response, expected):
    assert response.json()["code"] == expected.code


async def test_direct_and_thresholds(client):
    api = client
    initial = ok(await api.get(OWNER, "/rule/get", bizType=BIZ))
    assert initial == rule(
        1, enabled=False, firstUserIds=[], thresholdFen=None, secondUserIds=[], ccUserIds=[]
    )
    for action, opposite in (("settle", "void"), ("void", "settle")):
        rid = api.bill()
        assert ok(await api.put(A, CRM + "/" + action, {"id": rid})) is True
        original = api.state(rid)
        assert original[1] is not None
        assert ok(await api.put(A, CRM + "/" + action, {"id": rid})) is True
        assert api.state(rid) == original
        error(await api.put(A, CRM + "/" + opposite, {"id": rid}), Errors.STATE_CONFLICT)
    assert api.count("crm_bpm_instance") == 0 and api.inbox() == []
    version = await api.save()
    for amount in (999_999, 1_000_000):
        rid = api.bill(amount)
        before = len(api.inbox())
        iid = await api.submit(rid, version)
        assert api.state(rid) == ("OPEN", None)
        assert api.tasks(iid) == {B: "PENDING", C: "PENDING"}
        assert sorted(api.inbox()[before:]) == [B, C]
        todo = ok(await api.get(B, "/task/todo-page", page=1, pageSize=3))
        assert todo["total"] == 1
        item = todo["items"][0]
        assert item["instanceId"] == iid and item["taskId"] == api.task(iid, B)
        assert item["amountFen"] == amount and item["dueDate"] == "2026-01-01"
        assert item["assignedAt"].endswith("Z")
        assert not ok(await api.detail(B, iid))["needsSecond"]
        assert ok(await api.decide(B, iid)) == dict(
            instanceId=iid, status="APPROVED", currentStep=None
        )
        assert api.tasks(iid) == {B: "APPROVED", C: "CANCELLED"}
        assert ok(await api.get(C, "/task/done-page"))["total"] == 0
        assert sorted(api.inbox()[before:]) == [A, B, C, F]
        state, closed = api.state(rid)
        assert state == "RECEIVED" and closed is not None


async def test_second_step_visibility_cc_and_history(client):
    api = client
    version = await api.save(ccUserIds=[A, F])
    rid = api.bill()
    start = len(api.inbox())
    request = submission(rid, version)
    iid = ok(await api.put(A, CRM + "/settle", request))["instanceId"]
    for user in (D, E, F, G, OWNER):
        error(await api.detail(user, iid), Errors.NOT_VISIBLE)
    assert ok(await api.get(G, "/instance/my-page", requestId=request["requestId"])) == {
        "total": 0,
        "items": [],
    }
    assert (
        ok(await api.get(F, "/cc/my-page"))["total"]
        == api.one("SELECT COUNT(*) FROM crm_bpm_cc WHERE user_id=%s", F)[0]
    )
    for user, visible in (
        (A, [iid, True]),
        (B, [iid, True]),
        (F, [None, False]),
        (OWNER, [iid, False]),
    ):
        context = ok(
            await api.client.get(CRM + "/page", params={"id": rid}, headers=api.headers[user])
        )
        assert context == [True, version, {rid: visible}]
    first = ok(await api.detail(B, iid))
    assert first["canApprove"] and first["canReject"] and not first["canWithdraw"]
    assert [x["taskStatus"] for x in first["steps"][1]["assignees"]] == [None, None]
    assert api.tasks(iid) == {B: "PENDING", C: "PENDING"}
    error(
        await api.put(G, BPM + "/task/approve", {"taskId": api.task(iid, B), "opinion": None}),
        Errors.NOT_VISIBLE,
    )
    assert ok(await api.decide(C, iid, opinion="  已核对  ")) == dict(
        instanceId=iid, status="RUNNING", currentStep=2
    )
    assert api.tasks(iid) == {B: "CANCELLED", C: "APPROVED", D: "PENDING", E: "PENDING"}
    assert api.state(rid) == ("OPEN", None)
    error(await api.detail(B, iid), Errors.NOT_VISIBLE)
    error(await api.withdraw(iid), Errors.WITHDRAW_DENIED)
    error(await api.decide(C, iid), Errors.TASK_CLOSED)
    item = ok(await api.get(C, "/task/done-page", taskStatus="APPROVED"))["items"][0]
    assert (item["status"], item["taskStatus"], item["opinion"]) == (
        "RUNNING",
        "APPROVED",
        "已核对",
    )
    assert ok(await api.decide(D, iid))["status"] == "APPROVED"
    assert api.tasks(iid) == {B: "CANCELLED", C: "APPROVED", D: "APPROVED", E: "CANCELLED"}
    state = api.state(rid)
    assert state[0] == "RECEIVED" and state[1] is not None
    error(await api.decide(E, iid), Errors.TASK_CLOSED)
    assert api.state(rid) == state
    assert sorted(api.inbox()[start:]) == [A, B, C, D, E, F]
    assert api.one("SELECT COUNT(*) FROM system_notification_message WHERE user_type<>2") == (0,)
    item = ok(await api.get(C, "/task/done-page", entryNo=first["entryNo"]))["items"][0]
    assert item["status"] == item["taskStatus"] == "APPROVED"
    copied = ok(await api.get(F, "/cc/my-page", entryNo=first["entryNo"]))
    assert copied["total"] == 1 and copied["items"][0]["instanceId"] == iid
    detail = ok(await api.detail(F, iid))
    assert detail["copiedAt"] == copied["items"][0]["copiedAt"]
    assert detail["currentStep"] is None and detail["finishedAt"].endswith("Z")
    assert not any(detail[key] for key in ("myTaskId", "canApprove", "canReject", "canWithdraw"))
    msg = api.one("SELECT max(id) FROM system_notification_message WHERE user_id=%s", F)[0]
    ok(await api.put(F, "/admin-api/system/notification/message/update-read", {"ids": [str(msg)]}))
    assert api.one("SELECT read_status FROM system_notification_message WHERE id=%s", msg) == (1,)
    assert (
        await api.put(F, BPM + "/task/approve", {"taskId": api.task(iid, B), "opinion": None})
    ).json()["code"] != 0
    assert (await api.put(F, BPM + "/instance/withdraw", {"instanceId": iid})).json()["code"] != 0
    assert api.one("SELECT count(*) FROM crm_bpm_task WHERE assignee_id=%s", F) == (0,)
    mine = ok(
        await api.get(A, "/instance/my-page", requestId=request["requestId"], status="APPROVED")
    )
    assert mine["total"] == 1 and mine["items"][0]["instanceId"] == iid
    assert not mine["items"][0]["canWithdraw"]
    error(await api.put(A, CRM + "/settle", request), Errors.REQUEST_USED)


@pytest.mark.parametrize("step", (1, 2))
async def test_reject_withdraw_and_resubmit(client, step):
    api = client
    version = await api.save()
    rid = api.bill()
    iid = await api.submit(rid, version)
    if step == 2:
        ok(await api.decide(B, iid))
    target = B if step == 1 else D
    before = api.tasks(iid)
    assert (await api.decide(target, iid, "reject", "   ")).json()["code"] != 0
    assert api.tasks(iid) == before
    assert ok(await api.decide(target, iid, "reject", "  金额存疑 "))["status"] == "REJECTED"
    assert api.tasks(iid) == (
        {B: "REJECTED", C: "CANCELLED"}
        if step == 1
        else {B: "APPROVED", C: "CANCELLED", D: "REJECTED", E: "CANCELLED"}
    )
    assert api.state(rid) == ("OPEN", None)
    assert api.one("SELECT count(*) FROM crm_bpm_cc WHERE instance_id=%s", iid) == (0,)
    retry = await api.submit(rid, version)
    assert retry != iid
    assert ok(await api.withdraw(retry))["status"] == "WITHDRAWN"
    assert api.tasks(retry) == {B: "CANCELLED", C: "CANCELLED"}
    latest = await api.submit(rid, version)
    assert latest != retry and api.task(latest, B) != api.task(retry, B)
    for old in (iid, retry):
        error(await api.decide(B, old), Errors.TASK_CLOSED)
        error(await api.withdraw(old), Errors.WITHDRAW_DENIED)
    assert api.tasks(latest) == {B: "PENDING", C: "PENDING"}
    ok(await api.withdraw(latest))
    assert api.state(rid) == ("OPEN", None)
    assert api.one(
        "SELECT count(*) FROM crm_bpm_instance WHERE receivable_id=%s AND active_slot=id AND end_by IS NOT NULL AND finished_at IS NOT NULL AND current_step IS NULL",
        rid,
    ) == (3,)


async def compete(api, table, pk, first, second):
    """第三个连接持有首行锁。确认两个独立写事务先后排队后再放行。"""
    api.conn.begin()
    running = []
    try:
        api.one(f"SELECT id FROM {table} WHERE id=%s FOR UPDATE", pk)
        for run in (first, second):
            running.append(asyncio.create_task(run()))
            async with asyncio.timeout(18):
                while True:
                    if running[-1].done():
                        response = running[-1].result()
                        pytest.fail(f"未等锁就返回业务码 {response.json()['code']}")
                    waits = api.one(
                        """SELECT COUNT(DISTINCT THREAD_ID) FROM performance_schema.data_locks
                        WHERE OBJECT_SCHEMA=DATABASE() AND OBJECT_NAME=%s AND LOCK_STATUS='WAITING'""",
                        table,
                    )[0]
                    if waits == len(running):
                        break
                    await asyncio.sleep(0.025)
        # 取得应收前不得占有任务行锁。
        if table == "crm_receivable":
            assert api.one("""SELECT count(*) FROM performance_schema.data_locks
                WHERE OBJECT_SCHEMA=DATABASE() AND OBJECT_NAME IN ('crm_bpm_instance','crm_bpm_task')
                AND LOCK_TYPE='RECORD' AND LOCK_STATUS='GRANTED'""") == (0,)
    finally:
        api.conn.rollback()
        results = await asyncio.wait_for(asyncio.gather(*running), timeout=35)
    assert results[0].json()["code"] == 0
    assert results[1].json()["code"] != 0
    return results


async def test_submit_keys_and_configuration_races(client):
    api = client
    version = await api.save()
    for mode in ("same", "different", "employee"):
        rid = api.bill()
        before = len(api.inbox())
        req = submission(rid, version)
        other = submission(rid, version) if mode == "different" else req
        who = G if mode == "employee" else A
        first, last = await compete(
            api,
            "crm_receivable",
            rid,
            lambda: api.put(A, CRM + "/settle", req),
            lambda: api.put(who, CRM + "/settle", other),
        )
        error(last, Errors.ALREADY_RUNNING)
        iid = ok(first)["instanceId"]
        assert api.one(
            "SELECT count(*) FROM crm_bpm_instance WHERE receivable_id=%s AND active_slot=0", rid
        ) == (1,)
        assert api.tasks(iid) == {B: "PENDING", C: "PENDING"}
        assert sorted(api.inbox()[before:]) == [B, C]
        error(
            await api.put(A, CRM + "/settle", {**req, "ruleVersion": version + 1}),
            Errors.REQUEST_CONFLICT,
        )
        error(await api.put(A, CRM + "/settle", {**req, "id": api.bill()}), Errors.REQUEST_CONFLICT)
        ok(await api.withdraw(iid))
        error(await api.put(A, CRM + "/settle", req), Errors.REQUEST_USED)
    # 不同应收碰到同一请求键，锁规则后只能有一个绑定。
    x, y = api.bill(), api.bill()
    req = submission(x, version)
    path = BPM + "/rule/update"
    first, last = await compete(
        api,
        "crm_bpm_rule",
        10300000070001,
        lambda: api.put(A, CRM + "/settle", req),
        lambda: api.put(A, CRM + "/settle", {**req, "id": y}),
    )
    error(last, Errors.REQUEST_CONFLICT)
    iid = ok(first)["instanceId"]
    first, last = await compete(
        api,
        "crm_bpm_rule",
        10300000070001,
        lambda: api.put(OWNER, path, rule(version, enabled=False)),
        lambda: api.put(G, path, rule(version, firstUserIds=[C])),
    )
    error(last, Errors.RULE_CHANGED)
    assert ok(first) == rule(version + 1, enabled=False)
    error(await api.put(A, CRM + "/settle", {"id": x}), Errors.ALREADY_RUNNING)
    error(await api.put(A, CRM + "/void", {"id": x}), Errors.ALREADY_RUNNING)
    error(await api.put(A, CRM + "/settle", submission(y, version)), Errors.RULE_CHANGED)
    ok(await api.decide(B, iid))
    assert api.tasks(iid)[D] == "PENDING"
    ok(await api.decide(D, iid))
    version = await api.save(firstUserIds=[C], thresholdFen=None, secondUserIds=[])
    error(await api.put(A, CRM + "/settle", {"id": y}), Errors.RULE_CHANGED)
    error(await api.put(A, CRM + "/settle", submission(y, version - 1)), Errors.RULE_CHANGED)
    iid = await api.submit(y, version)
    assert api.tasks(iid) == {C: "PENDING"}
    ok(await api.withdraw(iid))


@pytest.mark.parametrize("reverse", [False, True])
async def test_locked_races_both_orders(client, reverse):
    api = client
    version = await api.save()
    for race in ("approve", "reject", "withdraw", "repeat", "void"):
        rid = api.bill()

        def submit():
            return api.put(A, CRM + "/settle", submission(rid, version))

        def void():
            return api.put(A, CRM + "/void", {"id": rid})

        if race == "void":
            first, second = (void, submit) if reverse else (submit, void)
            win, loss = await compete(api, "crm_receivable", rid, first, second)
            error(loss, Errors.STATE_CONFLICT if reverse else Errors.ALREADY_RUNNING)
            if reverse:
                assert api.state(rid)[0] == "VOID"
                assert api.one(
                    "SELECT count(*) FROM crm_bpm_instance WHERE receivable_id=%s", rid
                ) == (0,)
            else:
                assert api.state(rid) == ("OPEN", None)
                ok(await api.withdraw(ok(win)["instanceId"]))
            continue
        iid = await api.submit(rid, version)
        if race == "repeat":
            ok(await api.decide(B, iid))

        def approve():
            return api.decide(D if race == "repeat" else B, iid)

        def other():
            if race == "withdraw":
                return api.withdraw(iid)
            if race == "reject":
                return api.decide(C, iid, "reject", "驳回")
            return api.decide(D if race == "repeat" else C, iid)

        first, second = (other, approve) if reverse else (approve, other)
        start = len(api.inbox())
        win, loss = await compete(api, "crm_receivable", rid, first, second)
        error(
            loss,
            Errors.WITHDRAW_DENIED if race == "withdraw" and not reverse else Errors.TASK_CLOSED,
        )
        status = ok(win)["status"]
        tasks = api.tasks(iid)
        if race == "repeat":
            assert status == "APPROVED" and tasks[D] == "APPROVED" and tasks[E] == "CANCELLED"
            assert api.state(rid)[0] == "RECEIVED" and sorted(api.inbox()[start:]) == [A, F]
            assert api.one("SELECT count(*) FROM crm_bpm_cc WHERE instance_id=%s", iid) == (1,)
        elif reverse and race in ("reject", "withdraw"):
            assert status == ("REJECTED" if race == "reject" else "WITHDRAWN")
            assert tasks == {B: "CANCELLED", C: "REJECTED" if race == "reject" else "CANCELLED"}
            assert api.state(rid) == ("OPEN", None) and api.inbox()[start:] == [A]
        else:
            assert status == "RUNNING" and ok(win)["currentStep"] == 2
            assert tasks == {
                B: "CANCELLED" if reverse else "APPROVED",
                C: "APPROVED" if reverse else "CANCELLED",
                D: "PENDING",
                E: "PENDING",
            }
            assert sorted(api.inbox()[start:]) == [D, E]
            ok(await api.decide(D, iid, "reject", "结束"))


@contextmanager
def unavailable(api, users, field="status"):
    assert field in ("status", "deleted")
    try:
        for user in users:
            api.sql(
                f"UPDATE system_users SET {field}=%s WHERE id=%s", int(field == "deleted"), user
            )
        yield
    finally:
        for user in users:
            api.sql(f"UPDATE system_users SET {field}=%s WHERE id=%s", int(field == "status"), user)


@contextmanager
def revoke(api, uid, menu):
    try:
        api.sql("UPDATE system_role_menu SET deleted=1 WHERE role_id=%s AND menu_id=%s", uid, menu)
        yield
    finally:
        api.sql("UPDATE system_role_menu SET deleted=0 WHERE role_id=%s AND menu_id=%s", uid, menu)


async def test_personnel_revalidation_and_restricted_release(client):
    api = client
    version = await api.save()
    rid = api.bill()
    with unavailable(api, [F], "deleted"):
        error(
            await api.put(A, CRM + "/settle", submission(rid, version)), Errors.PARTICIPANT_INVALID
        )
        error(await api.put(OWNER, BPM + "/rule/update", rule(version)), Errors.PARTICIPANT_INVALID)
        disabled = await api.save(enabled=False)
        assert ok(await api.get(OWNER, "/rule/get", bizType=BIZ)) == rule(disabled, enabled=False)
    version = await api.save()
    iid = await api.submit(rid, version)
    with unavailable(api, [E]):
        error(await api.decide(B, iid), Errors.PARTICIPANT_INVALID)
        assert api.tasks(iid) == {B: "PENDING", C: "PENDING"}
        error(await api.terminate(iid), Errors.TERMINATE_DENIED)
        with revoke(api, A, 10000000700303):
            assert ok(await api.terminate(iid))["status"] == "TERMINATED"
        low = await api.submit(api.bill(100), version)
        ok(await api.decide(C, low))
    assert api.state(rid) == ("OPEN", None)
    iid = await api.submit(rid, version)
    with unavailable(api, [B, C]):
        error(await api.terminate(iid), Errors.TERMINATE_DENIED)
        ok(await api.withdraw(iid))
    iid = await api.submit(rid, version)
    with unavailable(api, [B]):
        assert (await api.decide(B, iid)).json()["code"] != 0
        ok(await api.decide(C, iid))
        detail = ok(await api.detail(A, iid))
        assert (
            next(u for u in detail["steps"][0]["assignees"] if u["userId"] == B)["displayName"]
            is None
        )
    error(await api.terminate(iid), Errors.TERMINATE_DENIED)
    with unavailable(api, [D, E]):
        assert (await api.terminate(iid, G)).json()["code"] != 0
        assert (
            await api.put(OWNER, BPM + "/instance/terminate", dict(instanceId=iid, reason=" "))
        ).json()["code"] != 0
        assert ok(await api.terminate(iid))["status"] == "TERMINATED"
    detail = ok(await api.detail(A, iid))
    assert detail["endBy"] == OWNER and detail["endReason"] == "人员已停用"
    assert api.state(rid) == ("OPEN", None)
    assert api.tasks(iid) == {B: "CANCELLED", C: "APPROVED", D: "CANCELLED", E: "CANCELLED"}
    iid = await api.submit(rid, version)
    ok(await api.decide(B, iid))
    with revoke(api, A, 10000000300111):
        error(await api.decide(D, iid), Errors.PARTICIPANT_INVALID)
        assert api.tasks(iid)[D] == "PENDING"
        ok(await api.terminate(iid))
    iid = await api.submit(rid, version)
    with revoke(api, A, 10000000300111):
        ok(await api.decide(B, iid, "reject", "授权失效"))
    iid = await api.submit(rid, version)
    ok(await api.decide(C, iid))
    start = len(api.inbox())
    with unavailable(api, [D, F]):
        ok(await api.decide(E, iid))
        assert api.inbox()[start:] == [A]
    assert api.one(
        "SELECT count(*) FROM crm_bpm_cc WHERE instance_id=%s AND user_id=%s", iid, F
    ) == (1,)
    with revoke(api, F, 10000000700402):
        assert (await api.detail(F, iid)).json()["code"] != 0
        assert (await api.get(F, "/cc/my-page")).json()["code"] != 0


async def test_rollback_at_final_step(client, monkeypatch):
    from framework.common.exception import ServiceException
    from module_crm.dal.mapper.bpm.bpm_cc_mapper import BpmCcMapper
    from module_crm.dal.mapper.bpm.bpm_instance_mapper import BpmInstanceMapper
    from module_crm.dal.mapper.bpm.bpm_task_mapper import BpmTaskMapper
    from module_crm.dal.mapper.receivable.crm_receivable_mapper import CrmReceivableMapper

    api = client
    version = await api.save()
    rid = api.bill()
    iid = await api.submit(rid, version)
    ok(await api.decide(C, iid))
    before = api.inbox()

    async def fail(*args):
        raise ServiceException(Errors.RECEIVABLE_CHANGED)

    async def zero(*args):
        return 0

    def unchanged():
        assert api.state(rid) == ("OPEN", None)
        assert api.tasks(iid) == {B: "CANCELLED", C: "APPROVED", D: "PENDING", E: "PENDING"}
        assert api.inbox() == before
        assert api.one(
            "SELECT status,current_step,active_slot FROM crm_bpm_instance WHERE id=%s", iid
        ) == ("RUNNING", 2, 0)
        assert api.one("SELECT count(*) FROM crm_bpm_cc WHERE instance_id=%s", iid) == (0,)

    for cls, method, inject in (
        (TestSettlement, "apply_approved", fail),
        (BpmCcMapper, "insert_batch", fail),
        (CrmReceivableMapper, "close_open", zero),
    ):
        with monkeypatch.context() as patch:
            patch.setattr(cls, method, inject)
            error(await api.decide(D, iid), Errors.RECEIVABLE_CHANGED)
            unchanged()
    for cls, method in (
        (BpmTaskMapper, "decide"),
        (BpmTaskMapper, "cancel"),
        (BpmInstanceMapper, "transition"),
    ):
        with monkeypatch.context() as patch:
            patch.setattr(cls, method, zero)
            error(await api.decide(D, iid), Errors.TASK_CLOSED)
            unchanged()
    api.sql("UPDATE crm_receivable SET amount_fen=amount_fen+1 WHERE id=%s", rid)
    error(await api.decide(D, iid), Errors.RECEIVABLE_CHANGED)
    unchanged()
    api.sql("UPDATE crm_receivable SET amount_fen=amount_fen-1 WHERE id=%s", rid)
    api.sql("UPDATE crm_customer SET name='已改名' WHERE id=91")
    ok(await api.decide(D, iid))
    assert api.state(rid)[0] == "RECEIVED"
    assert api.one("SELECT count(*) FROM crm_bpm_cc WHERE instance_id=%s", iid) == (1,)
    assert sorted(api.inbox()[len(before) :]) == [A, F]
    error(await api.decide(D, iid), Errors.TASK_CLOSED)


async def test_request_loss_notifications_and_access(client, crm_app, monkeypatch):
    from httpx import ReadError

    from module_system.api.notification.notice_api_impl import NoticeApiImpl

    api = client
    version = await api.save(thresholdFen=None, secondUserIds=[])
    rid = api.bill()
    req = submission(rid, version)
    before = len(api.inbox())
    send = NoticeApiImpl.send_notice_direct

    async def partial_outage(self, dto):
        if dto.user_ids == [int(B)]:
            raise RuntimeError("delivery unavailable")
        return await send(self, dto)

    class LostReply(ASGITransport):
        async def handle_async_request(self, request):
            response = await super().handle_async_request(request)
            await response.aclose()
            raise ReadError("response lost", request=request)

    with monkeypatch.context() as patch:
        patch.setattr(NoticeApiImpl, "send_notice_direct", partial_outage)
        async with AsyncClient(
            transport=LostReply(app=crm_app[0]), base_url="http://testserver"
        ) as disconnected:
            with pytest.raises(ReadError):
                await disconnected.put(CRM + "/settle", json=req, headers=api.headers[A])
    assert api.inbox()[before:] == [C]
    iid = str(
        api.one("SELECT id FROM crm_bpm_instance WHERE receivable_id=%s AND active_slot=0", rid)[0]
    )
    assert api.tasks(iid) == {B: "PENDING", C: "PENDING"}
    ok(await api.decide(C, iid))
    page = ok(await api.get(A, "/instance/my-page", requestId=req["requestId"]))
    assert page["total"] == 1
    item = page["items"][0]
    assert (item["instanceId"], item["receivableId"], item["status"]) == (iid, rid, "APPROVED")
    assert ok(await api.detail(A, iid))["status"] == "APPROVED"
    error(await api.put(A, CRM + "/settle", req), Errors.REQUEST_USED)
    assert api.one("SELECT count(*) FROM crm_bpm_instance WHERE receivable_id=%s", rid) == (1,)
    assert sorted(api.inbox()[before:]) == [A, C, F]
    assert api.one(
        "SELECT count(*) FROM system_notification_message WHERE notice_content LIKE %s",
        "%审批测试%",
    ) == (0,)
    with revoke(api, C, 10000000700202):
        assert (await api.detail(C, iid)).json()["code"] != 0
    error(await api.detail(G, iid), Errors.NOT_VISIBLE)
    error(await api.detail(G, "99999"), Errors.NOT_VISIBLE)
    assert (await api.get(G, "/instance/my-page", starterId=A)).json()["code"] != 0
    assert (await api.get(A, "/rule/get", bizType=BIZ)).json()["code"] != 0
    assert (await api.get(G, "/task/todo-page", assigneeId=B)).json()["code"] != 0
    assert (await api.get(G, "/task/todo-page", page_size=15)).json()["code"] != 0
    member = ok(
        await api.client.post(
            "/app-api/member/auth/login", json={"mobile": "13910000001", "password": crm_app[1]}
        )
    )
    response = await api.client.get(
        BPM + "/instance/get",
        params={"instanceId": iid},
        headers={"Authorization": "Bearer " + member["accessToken"]},
    )
    assert response.json()["code"] != 0


async def test_rules_identity_and_release_guards(client, monkeypatch):
    from module_system.api.permission.dto.dept_data_permission_resp_dto import (
        DeptDataPermissionRespDTO,
    )
    from module_system.api.permission.permission_api_impl import PermissionApiImpl
    from module_system.api.user.admin_user_api_impl import AdminUserApiImpl

    api = client
    version = await api.save()
    rid = api.bill()
    for values, code in (
        (dict(firstUserIds=[]), Errors.RULE_INVALID),
        (dict(firstUserIds=[B, B]), Errors.PARTICIPANT_INVALID),
        (dict(firstUserIds=[F]), Errors.PARTICIPANT_INVALID),
        (dict(firstUserIds=[B, D]), Errors.PARTICIPANT_INVALID),
        (dict(ccUserIds=[B]), Errors.PARTICIPANT_INVALID),
    ):
        error(await api.put(OWNER, BPM + "/rule/update", rule(version, **values)), code)
    assert ok(await api.get(OWNER, "/rule/get", bizType=BIZ)) == rule(version)
    assert (await api.put(OWNER, BPM + "/rule/update", {**rule(version), "newStatus": 1})).json()[
        "code"
    ] != 0
    version = await api.save(firstUserIds=[G])
    error(await api.put(G, CRM + "/settle", submission(rid, version)), Errors.SELF_APPROVAL)
    version = await api.save()
    original = AdminUserApiImpl.get_user_list

    async def limited(self, ids):
        return [entry for entry in await original(self, ids) if entry.id != int(B)]

    with monkeypatch.context() as patch:
        patch.setattr(AdminUserApiImpl, "get_user_list", limited)
        error(
            await api.put(A, CRM + "/settle", submission(rid, version)), Errors.PARTICIPANT_INVALID
        )
    with revoke(api, A, 10000000700302):
        assert (await api.put(A, CRM + "/settle", submission(rid, version))).json()["code"] != 0
    iid = await api.submit(rid, version)
    with monkeypatch.context() as patch:
        patch.setattr(AdminUserApiImpl, "get_user_list", limited)
        detail = ok(await api.detail(A, iid))
        assert (
            next(x for x in detail["steps"][0]["assignees"] if x["userId"] == B)["displayName"]
            is None
        )
    with revoke(api, B, 10000000700103):
        detail = ok(await api.detail(B, iid))
        assert not detail["canApprove"] and not detail["canReject"] and detail["myTaskId"] is None
        assert (await api.decide(B, iid)).json()["code"] != 0
    ok(await api.decide(B, iid))
    calls = []

    async def scope(self, uid):
        calls.append(uid)
        return DeptDataPermissionRespDTO(all=len(calls) == 1)

    with unavailable(api, [D, E]), monkeypatch.context() as patch:
        patch.setattr(PermissionApiImpl, "get_dept_data_permission", scope)
        error(await api.terminate(iid), Errors.TERMINATE_DENIED)
        assert calls == [int(OWNER), int(OWNER)]
    granted = PermissionApiImpl.get_user_permission_codes

    async def outage(self, uid):
        from framework.common.exception import ServiceException

        if uid == int(A):
            raise ServiceException(Errors.AUTH_CHANGED)
        return await granted(self, uid)

    with monkeypatch.context() as patch:
        patch.setattr(PermissionApiImpl, "get_user_permission_codes", outage)
        error(await api.terminate(iid), Errors.AUTH_CHANGED)
    assert api.tasks(iid)[D] == "PENDING"
    error(await api.terminate(iid), Errors.TERMINATE_DENIED)
    ok(await api.decide(D, iid, "reject", "结束"))


async def test_authorization_change_while_waiting(client):
    api = client
    version = await api.save()
    rid = api.bill()
    iid = await api.submit(rid, version)
    before = api.inbox()
    api.conn.begin()
    try:
        api.one("SELECT id FROM crm_receivable WHERE id=%s FOR UPDATE", rid)
        request = asyncio.create_task(api.decide(B, iid))
        async with asyncio.timeout(15):
            while not api.one("""SELECT count(*) FROM performance_schema.data_locks WHERE OBJECT_SCHEMA=DATABASE()
                AND OBJECT_NAME='crm_receivable' AND LOCK_STATUS='WAITING'""")[0]:
                await asyncio.sleep(0.02)
        api.sql("UPDATE system_authorization_revision SET revision=revision+1 WHERE id=1")
        api.conn.commit()
    finally:
        api.conn.rollback()
    error(await asyncio.wait_for(request, timeout=20), Errors.AUTH_CHANGED)
    assert api.tasks(iid) == {B: "PENDING", C: "PENDING"}
    assert api.inbox() == before and api.state(rid) == ("OPEN", None)


async def test_invalid_storage_blocks_reads_and_settlement(client):
    api = client
    version = await api.save()
    rid = api.bill()
    for broken, restore in (
        ("deleted=1", "deleted=0"),
        ("first_user_ids='[1]'", 'first_user_ids=\'["202","203"]\''),
    ):
        try:
            api.sql("UPDATE crm_bpm_rule SET " + broken)
            error(await api.get(OWNER, "/rule/get", bizType=BIZ), Errors.RULE_INVALID)
            error(await api.put(A, CRM + "/settle", submission(rid, version)), Errors.RULE_INVALID)
            assert api.state(rid) == ("OPEN", None)
        finally:
            api.sql("UPDATE crm_bpm_rule SET " + restore)


async def test_locale_and_text_only_notifications(client):
    api = client
    version = await api.save(thresholdFen=None, secondUserIds=[])
    rid = api.bill()
    req = submission(rid, version)
    english = {"Accept-Language": "en-US"}
    reply = await api.client.put(CRM + "/settle", json=req, headers={**api.headers[A], **english})
    iid = ok(reply)["instanceId"]
    pending = api.one(
        "SELECT notice_title,notice_content FROM system_notification_message WHERE user_id=%s ORDER BY id DESC LIMIT 1",
        B,
    )
    assert pending == ("Pending approval", "You have a new approval task. See My pending tasks.")
    result = await api.client.put(
        BPM + "/task/reject",
        headers={**api.headers[B], **english},
        json=dict(taskId=api.task(iid, B), opinion="不进通知的意见"),
    )
    assert ok(result)["status"] == "REJECTED"
    title, text = api.one(
        "SELECT notice_title,notice_content FROM system_notification_message WHERE user_id=%s ORDER BY id DESC LIMIT 1",
        A,
    )
    assert title == "Approval result" and "Rejected" in text and "My requests" in text
    assert "不进通知" not in text and "审批测试" not in text
    response = await api.client.put(
        CRM + "/settle", json=req, headers={**api.headers[A], **english}
    )
    error(response, Errors.REQUEST_USED)
    assert "ended" in response.json()["message"]
