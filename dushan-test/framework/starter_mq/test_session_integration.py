import asyncio
from datetime import UTC, datetime, timedelta
from uuid import uuid4

import pytest

from framework.starter_mq.model.publish_command import PublishCommand
from framework.starter_security.core.opaque_token import OpaqueToken
from framework.starter_security.definitions.enums.security_realm import SecurityRealm
from framework.starter_security.model.login_session import LoginSession
from framework.starter_web.routing.route_policy import RoutePolicy
from starter_mq.test_reliability import simulate_capacity_rejection

pytestmark = pytest.mark.parametrize("mq_sql_options", [{"session": True}], indirect=True)


async def publish_as_member(case, behavior):
    token = OpaqueToken.generate()
    identity = LoginSession(
        application_id="dushan-ai-native",
        domain="admin",
        token_digest=OpaqueToken.digest(token),
        session_id=uuid4().hex,
        family_id=uuid4().hex,
        account_id="m1",
        realm=SecurityRealm.ACCOUNT,
        expires_at=datetime.now(UTC) + timedelta(minutes=15),
        revoked=False,
        account_enabled=True,
        credential_revision=1,
        current_credential_revision=1,
        authorization_revision="1",
        scopes=frozenset({"read"}),
    )
    case.tokens.sessions[identity.token_digest] = identity
    command = PublishCommand(
        "events",
        case.module.definition.mode,
        case.module.Payload(value=1, behavior=behavior),
        workload_capability="mq:test",
    )
    receipt = await case.app.state.security.run(
        token, RoutePolicy(permissions=("read",)), lambda: case.service.publish(command)
    )
    return identity, receipt.message_id


async def test_member_message_restores_session_and_data_permission(mq_sql_case):
    case = mq_sql_case
    identity, message_id = await publish_as_member(case, "ok")
    await case.until(lambda: len(case.probe.records) == 1)
    assert case.probe.visible == [[identity.account_id]]
    assert case.probe.records[0].state.value == "succeeded"
    assert case.probe.runs == [(1, 0, message_id)]
    assert all(not execution.active for execution in case.probe.executions)


async def test_member_revision_is_rechecked_on_retry(mq_sql_case, monkeypatch):
    case = mq_sql_case
    messages = case.app.state.security._messages
    original_verify = messages.verify
    second_verify_entered = asyncio.Event()
    revision_updated = asyncio.Event()
    events = []
    verify_calls = 0

    async def gated_verify(proof, payload, *, application_id, domain, audience):
        nonlocal verify_calls
        verify_calls += 1
        call_no = verify_calls
        events.append(("verify_enter", call_no))
        if call_no == 2:
            second_verify_entered.set()
            await asyncio.wait_for(revision_updated.wait(), timeout=5.0)
        events.append(("verify_execute", call_no))
        return await original_verify(
            proof, payload, application_id=application_id, domain=domain, audience=audience
        )

    monkeypatch.setattr(messages, "verify", gated_verify)
    simulate_capacity_rejection(case, monkeypatch)
    identity, message_id = await publish_as_member(case, "retry")
    try:
        await case.until(lambda: len(case.probe.records) >= 1)
        await asyncio.wait_for(second_verify_entered.wait(), timeout=5.0)
        assert [
            (row.context.message_id, row.context.attempt, row.state.value)
            for row in case.probe.records
        ] == [(message_id, 0, "retry")]
        case.tokens.sessions[identity.token_digest] = identity.model_copy(
            update={"authorization_revision": "2"}
        )
        events.append(("revision_updated", "2"))
        revision_updated.set()
        await case.until(lambda: len(case.probe.records) == 2)
        await asyncio.wait_for(asyncio.gather(*tuple(case.runtime.pending)), timeout=5.0)
    finally:
        revision_updated.set()

    assert verify_calls == 2
    assert events == [
        ("verify_enter", 1),
        ("verify_execute", 1),
        ("verify_enter", 2),
        ("revision_updated", "2"),
        ("verify_execute", 2),
    ]
    assert [
        (row.context.message_id, row.context.attempt, row.state.value) for row in case.probe.records
    ] == [
        (message_id, 0, "retry"),
        (message_id, 1, "rejected"),
    ]
    assert case.probe.records[1].error_type == "SecurityException"
    assert case.probe.runs == [(1, 0, message_id)]
    assert case.probe.visible == [[identity.account_id]]
    assert not case.probe.finished


async def test_revoked_session_on_retry_rejects_deterministically_by_event_order(
    mq_sql_case, monkeypatch
):
    case = mq_sql_case
    messages = case.app.state.security._messages
    original_verify = messages.verify
    second_verify_entered = asyncio.Event()
    revoked_applied = asyncio.Event()
    events = []
    verify_calls = 0

    async def gated_verify(proof, payload, *, application_id, domain, audience):
        nonlocal verify_calls
        verify_calls += 1
        call_no = verify_calls
        events.append(("verify_enter", call_no))
        if call_no == 2:
            second_verify_entered.set()
            await asyncio.wait_for(revoked_applied.wait(), timeout=5.0)
        events.append(("verify_execute", call_no))
        return await original_verify(
            proof, payload, application_id=application_id, domain=domain, audience=audience
        )

    monkeypatch.setattr(messages, "verify", gated_verify)
    simulate_capacity_rejection(case, monkeypatch)
    identity, message_id = await publish_as_member(case, "retry")
    try:
        await case.until(lambda: len(case.probe.records) >= 1)
        await asyncio.wait_for(second_verify_entered.wait(), timeout=5.0)
        assert [
            (row.context.message_id, row.context.attempt, row.state.value)
            for row in case.probe.records
        ] == [(message_id, 0, "retry")]
        await case.tokens.revoke(identity)
        events.append(("session_revoked", identity.family_id))
        revoked_applied.set()
        await case.until(lambda: len(case.probe.records) == 2)
        await asyncio.wait_for(asyncio.gather(*tuple(case.runtime.pending)), timeout=5.0)
    finally:
        revoked_applied.set()

    assert verify_calls == 2
    assert events == [
        ("verify_enter", 1),
        ("verify_execute", 1),
        ("verify_enter", 2),
        ("session_revoked", identity.family_id),
        ("verify_execute", 2),
    ]
    assert [
        (row.context.message_id, row.context.attempt, row.state.value) for row in case.probe.records
    ] == [
        (message_id, 0, "retry"),
        (message_id, 1, "rejected"),
    ]
    assert case.probe.records[1].error_type == "SecurityException"
    assert case.probe.runs == [(1, 0, message_id)]
    assert case.probe.visible == [[identity.account_id]]
    assert not case.probe.finished
