"""真实 CRM 与审批共用写事务，第二条连接在指定时点提交撤权。"""

import asyncio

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
    login,
    ok,
    receipt,
    rule,
    seed,
    submission,
)
from httpx import ASGITransport, AsyncClient

from framework.starter_database.public import SessionProvider
from framework.starter_di.public import ApplicationContext
from module_crm.definitions.constants.error_code_constants import ErrorCodeConstants as Errors
from module_crm.service.bpm.bpm_access_service_impl import BpmAccessServiceImpl

pytestmark = pytest.mark.asyncio(loop_scope="module")


@pytest_asyncio.fixture(scope="module", loop_scope="module")
async def staff(crm_app, crm_database):
    app, password = crm_app
    conn = crm_database[0][2]
    seed(conn)
    async with AsyncClient(
        transport=ASGITransport(app=app), base_url="http://testserver"
    ) as client:
        headers = {uid: await login(client, uid, password) for uid in (OWNER, A, B)}
        yield client, headers, conn


@pytest.mark.parametrize(
    ("action", "timing"),
    [
        ("approve", "waiting"),
        ("approve", "snapshot"),
        ("submit", "snapshot"),
        ("settle", "snapshot"),
        ("void", "snapshot"),
    ],
)
async def test_revocation_before_commit(staff, monkeypatch, action, timing):
    client, headers, conn = staff
    config = BPM + "/rule"
    current = ok(await client.get(config + "/get", params={"bizType": BIZ}, headers=headers[OWNER]))
    data = rule(
        current["version"],
        enabled=action in ("approve", "submit"),
        thresholdFen=None,
        secondUserIds=[],
    )
    version = ok(await client.put(config + "/update", json=data, headers=headers[OWNER]))["version"]
    rid = receipt(conn)
    submit = submission(rid, version)
    menu = 10000000300112 if action == "void" else 10000000300111
    grant = "SELECT deleted FROM system_role_menu WHERE role_id=%s AND menu_id=%s"

    with conn.cursor() as cur:

        def one(sql, *args):
            cur.execute(sql, args)
            (row,) = cur.fetchall()
            return row

        def totals():
            return one(
                "SELECT (SELECT count(*) FROM crm_bpm_instance), "
                "(SELECT count(*) FROM crm_bpm_task), (SELECT count(*) FROM crm_bpm_cc), "
                "(SELECT count(*) FROM system_notification_message)"
            )

        def set_revoked(deleted):
            # 与授权保存同序。若业务提前占了版本锁，立即失败，避免两个连接互等。
            cur.execute(
                "SELECT revision FROM system_authorization_revision WHERE id=1 FOR UPDATE NOWAIT"
            )
            cur.execute(
                "UPDATE system_role_menu SET deleted=%s WHERE role_id=%s AND menu_id=%s",
                (deleted, A, menu),
            )
            assert cur.rowcount == 1
            cur.execute("UPDATE system_authorization_revision SET revision=revision+1 WHERE id=1")
            assert cur.rowcount == 1
            conn.commit()

        if action == "approve":
            result = ok(await client.put(CRM + "/settle", json=submit, headers=headers[A]))
            iid = result["instanceId"]
            (task,) = one(
                "SELECT id FROM crm_bpm_task WHERE instance_id=%s AND assignee_id=%s", iid, B
            )
            request = client.put(
                BPM + "/task/approve",
                json={"taskId": str(task), "opinion": None},
                headers=headers[B],
            )
        else:
            path = "/void" if action == "void" else "/settle"
            body = submit if action == "submit" else {"id": rid}
            request = client.put(CRM + path, json=body, headers=headers[A])

        before = totals()
        (revision,) = one("SELECT revision FROM system_authorization_revision WHERE id=1")
        conn.begin()
        try:
            if timing == "waiting":
                one("SELECT id FROM crm_receivable WHERE id=%s FOR UPDATE", rid)
                async with asyncio.timeout(20), asyncio.TaskGroup() as group:
                    pending = group.create_task(request)
                    while not one(
                        "SELECT count(*) FROM performance_schema.data_locks "
                        "WHERE OBJECT_SCHEMA=DATABASE() AND OBJECT_NAME='crm_receivable' "
                        "AND LOCK_STATUS='WAITING'"
                    )[0]:
                        assert not pending.done()
                        await asyncio.sleep(0.02)
                    set_revoked(1)
                response = pending.result()
            else:
                require = BpmAccessServiceImpl.require

                async def after_read(self, required):
                    result = await require(self, required)
                    # 入口预检不触发。锁内的真实权限查询已建立可重复读快照。
                    if ApplicationContext.lookup(SessionProvider).in_transaction():
                        set_revoked(1)
                    return result

                monkeypatch.setattr(BpmAccessServiceImpl, "require", after_read)
                response = await asyncio.wait_for(request, timeout=20)
            assert one("SELECT revision FROM system_authorization_revision WHERE id=1") == (
                revision + 1,
            )
            assert one(grant, A, menu) == (1,)
            assert response.json()["code"] == Errors.AUTH_CHANGED.code
            assert one("SELECT state,closed_at FROM crm_receivable WHERE id=%s", rid) == (
                "OPEN",
                None,
            )
            assert totals() == before
            if action == "approve":
                assert one(
                    "SELECT status,current_step,active_slot FROM crm_bpm_instance WHERE id=%s", iid
                ) == ("RUNNING", 1, 0)
                cur.execute("SELECT assignee_id,status FROM crm_bpm_task WHERE instance_id=%s", iid)
                assert dict(cur.fetchall()) == {int(B): "PENDING", int(C): "PENDING"}
        finally:
            conn.rollback()
            # 仅恢复已提交的撤权，避免在锁屏障失败时覆盖原始错误。
            if one(grant, A, menu) == (1,):
                conn.begin()
                set_revoked(0)
