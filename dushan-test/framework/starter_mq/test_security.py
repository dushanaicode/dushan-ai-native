import asyncio
import base64
import hashlib
import hmac
import logging
import time

import pytest

from starter_mq.test_reliability import simulate_capacity_rejection


@pytest.mark.parametrize("mq_backend", ["stream", "pubsub", "rabbitmq", "kafka"], indirect=True)
async def test_tampered_signature_is_not_trusted(mq_case):
    case = mq_case
    message = await case.prepare(1)
    changed = message.envelope.model_copy(
        update={"payload": base64.b64encode(b'{"value":999}').decode()}
    )
    await case.runtime.backend.publish("events", message.mode, case.runtime.codec.encode(changed))
    await case.publish(2)
    await case.until(lambda: 2 in case.probe.finished)
    await asyncio.gather(*tuple(case.runtime.pending))
    assert [row[0] for row in case.probe.runs] == [2]
    assert case.runtime.rejected == 1


@pytest.mark.parametrize("mq_backend", ["stream", "rabbitmq", "kafka"], indirect=True)
@pytest.mark.parametrize("attack", ["revoked", "expired", "proof_body"])
async def test_current_authority_and_message_binding(mq_case, attack):
    case = mq_case
    message = await case.prepare(1)
    envelope = message.envelope
    if attack == "revoked":
        case.probe.revoked = True
    elif attack == "expired":
        now = time.time()
        envelope = envelope.model_copy(
            update={"issued_at": now - 120, "ready_at": now - 120, "expires_at": now - 60}
        )
    else:
        envelope = envelope.model_copy(
            update={"payload": base64.b64encode(b'{"value":999}').decode()}
        )
    body = case.runtime.codec.encode(case.runtime.codec.sign(envelope))
    await case.runtime.backend.publish("events", message.mode, body)
    await case.until(lambda: len(case.probe.records) == 1)
    assert not case.probe.runs
    assert case.probe.records[0].state.value == "rejected"


@pytest.mark.parametrize("mq_options", [{"external": True}], indirect=True)
@pytest.mark.parametrize("mq_backend", ["stream", "rabbitmq", "kafka"], indirect=True)
async def test_external_authentication_and_retry_reverify_security(mq_case, monkeypatch):
    case = mq_case
    simulate_capacity_rejection(case, monkeypatch)
    prepared = await case.prepare(1, behavior="retry")
    body = case.runtime.codec.encode(prepared.envelope)
    signature = hmac.new(case.module.External.SECRET, body, hashlib.sha256).hexdigest().encode()
    external = base64.b64encode(body) + b"." + signature
    await case.runtime.backend.publish("events", prepared.mode, external)
    await case.until(lambda: len(case.probe.records) == 2)
    assert [row[1] for row in case.probe.runs] == [0, 1]
    assert case.probe.finished == [1]


@pytest.mark.parametrize("mq_backend", ["stream", "rabbitmq", "kafka"], indirect=True)
async def test_authority_dependency_failure_is_not_acknowledged_as_invalid(mq_case):
    case = mq_case
    prepared = await case.prepare(1)
    case.probe.auth_failure = True
    await case.service.send_prepared(prepared)
    await case.until(lambda: len(case.probe.records) == 1)
    case.probe.auth_failure = False
    await case.until(lambda: len(case.probe.records) == 2)
    assert len(case.probe.runs) == 1
    assert case.probe.runs[0][1] == 1
    assert case.runtime.rejected == 0


@pytest.mark.parametrize("mq_backend", ["stream", "rabbitmq", "kafka"], indirect=True)
async def test_logs_do_not_expose_payload_or_proof(mq_case, caplog, capsys, monkeypatch):
    case = mq_case
    simulate_capacity_rejection(case, monkeypatch)
    caplog.set_level(logging.DEBUG)
    prepared = await case.prepare(1, behavior="fail")
    await case.service.send_prepared(prepared)
    await case.until(lambda: len(case.probe.records) == 3)
    text = caplog.text + capsys.readouterr().out
    assert "sensitive-mq-payload" not in text
    assert prepared.envelope.proof not in text
    assert prepared.envelope.payload not in text
    assert prepared.envelope.signature not in text


@pytest.mark.parametrize("mq_options", [{"member_consumer": True}], indirect=True)
@pytest.mark.parametrize("mq_backend", ["stream", "rabbitmq", "kafka"], indirect=True)
async def test_two_domain_workload_publish_consume_retry_and_cross_domain_replay_rejection(
    mq_case, monkeypatch
):
    case = mq_case
    simulate_capacity_rejection(case, monkeypatch)

    admin_ok = await case.publish(1, domain="admin", destination="events")
    member_retry = await case.publish(
        2, behavior="retry", domain="member", destination="member_events"
    )
    await case.until(
        lambda: (
            len(
                [row for row in case.probe.records if row.context.message_id == admin_ok.message_id]
            )
            == 1
            and len(
                [
                    row
                    for row in case.probe.records
                    if row.context.message_id == member_retry.message_id
                ]
            )
            == 2
        )
    )

    admin_records = [
        row for row in case.probe.records if row.context.message_id == admin_ok.message_id
    ]
    member_records = [
        row for row in case.probe.records if row.context.message_id == member_retry.message_id
    ]
    assert [(row.context.attempt, row.state.value) for row in admin_records] == [(0, "succeeded")]
    assert [(row.context.attempt, row.state.value) for row in member_records] == [
        (0, "retry"),
        (1, "succeeded"),
    ]
    assert (1, 0, admin_ok.message_id, "admin") in case.probe.domains
    assert (2, 0, member_retry.message_id, "member") in case.probe.domains
    assert (2, 1, member_retry.message_id, "member") in case.probe.domains

    # 错域重放：admin 签发投往 member_events、member 签发投往 events 均被拒且零业务执行。
    cross_admin_to_member = await case.publish(3, domain="admin", destination="member_events")
    cross_member_to_admin = await case.publish(4, domain="member", destination="events")
    await case.until(
        lambda: (
            len(
                [
                    row
                    for row in case.probe.records
                    if row.context.message_id == cross_admin_to_member.message_id
                ]
            )
            == 1
            and len(
                [
                    row
                    for row in case.probe.records
                    if row.context.message_id == cross_member_to_admin.message_id
                ]
            )
            == 1
        )
    )
    await asyncio.wait_for(asyncio.gather(*tuple(case.runtime.pending)), timeout=5.0)
    for message_id in (cross_admin_to_member.message_id, cross_member_to_admin.message_id):
        matched = [row for row in case.probe.records if row.context.message_id == message_id]
        assert len(matched) == 1
        assert matched[0].state.value == "rejected"
        assert all(run[2] != message_id for run in case.probe.runs)


@pytest.mark.parametrize(
    "raw",
    [
        "",
        "null",
        "[]",
        "{}",
        "{",
        '{"rabbitmq": []}',
        '{"rabbitmq": "hidden-value"}',
        '{"kafka": []}',
        '{"kafka": "hidden-value"}',
        '{"kafka": [""]}',
        '{"unknown":"hidden-value"}',
    ],
)
async def test_invalid_messaging_targets_fail_before_redis_skip(monkeypatch, raw):
    from .conftest import mq_case

    monkeypatch.setenv("DUSHAN_MQ_TARGETS", raw)
    monkeypatch.delenv("DUSHAN_DP_REDIS_PORT", raising=False)
    async with asyncio.timeout(5):
        with pytest.raises((ValueError, pytest.skip.Exception)) as caught:
            await anext(mq_case.__wrapped__("kafka", {}, None, None, None))
    assert isinstance(caught.value, ValueError)
    assert "DUSHAN_MQ_TARGETS" in str(caught.value)
    assert "hidden-value" not in str(caught.value)


def test_missing_and_valid_messaging_targets(monkeypatch):
    from .conftest import _mq_targets

    monkeypatch.delenv("DUSHAN_MQ_TARGETS", raising=False)
    assert _mq_targets() == {}
    monkeypatch.setenv(
        "DUSHAN_MQ_TARGETS", '{"rabbitmq":"amqp://localhost","kafka":["localhost:9092"]}'
    )
    assert _mq_targets() == {"rabbitmq": "amqp://localhost", "kafka": ["localhost:9092"]}
