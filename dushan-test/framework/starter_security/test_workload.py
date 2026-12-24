import secrets
from datetime import datetime, timedelta, timezone

import pytest

from framework.starter_security.definitions.constants.security_error_codes import SecurityErrorCodes
from framework.starter_security.exception.security_exception import SecurityException
from framework.starter_security.model.workload_identity import WorkloadIdentity
from framework.starter_security.model.workload_message import WorkloadMessage
from framework.starter_web.routing.route_policy import RoutePolicy

from .test_context_and_adapters import MessageProofs


class WorkloadProofs(MessageProofs):
    """只验证 SPI，不代表完成 Job 凭据或 broker 的密码学认证。"""

    def __init__(self):
        super().__init__()
        self.workloads = {}

    def add(self, identity, payload=b"body", *, capability="notification:dispatch"):
        proof = secrets.token_bytes(32)
        self.workloads[proof] = (identity, payload, capability)
        return proof

    async def verify_workload(self, proof, payload, **kwargs):
        if proof not in self.workloads or self.workloads[proof][1] != payload:
            raise SecurityException(SecurityErrorCodes.INVALID)
        identity, _, capability = self.workloads.pop(proof)
        return WorkloadMessage(identity=identity, capability=capability)

    async def issue_workload(self, identity, payload, *, audience, capability):
        return self.add(
            identity.model_copy(update={"audience": audience}),
            payload,
            capability=capability,
        )


async def test_system_workload_is_authenticated_narrow_and_not_a_login_identity(security_factory):
    messages = WorkloadProofs()
    async with security_factory(messages=messages) as case:
        identity = WorkloadIdentity(
            application_id=case.service.settings.application_id,
            domain="admin",
            service_id="outbox-job",
            audience="notifications",
            capabilities=frozenset({"notification:dispatch"}),
            expires_at=datetime.now(timezone.utc) + timedelta(minutes=1),
        )
        proof = messages.add(identity)

        async def consume(payload):
            assert payload == b"body"
            assert case.service.context.current() is None
            assert case.service.context.get_current_account_id() is None
            assert case.service.context.current_workload().service_id == "outbox-job"
            with pytest.raises(SecurityException):
                await case.service.has_permissions("*:*:*")
            with pytest.raises(SecurityException):
                await case.service.issue_workload_message(
                    b"body", audience="notifications", capability="admin:all"
                )
            return await case.service.issue_workload_message(
                b"body", audience="notifications", capability="notification:dispatch"
            )

        with pytest.raises(SecurityException):
            await case.service.run_workload_message(
                proof,
                b"tampered",
                consume,
                audience="notifications",
                capability="notification:dispatch",
            )
        next_proof = await case.service.run_workload_message(
            proof, b"body", consume, audience="notifications", capability="notification:dispatch"
        )
        assert next_proof != proof and case.service.context.current_workload() is None
        with pytest.raises(SecurityException):
            await case.service.run_workload_message(
                proof,
                b"body",
                consume,
                audience="notifications",
                capability="notification:dispatch",
            )
        token, _ = await case.issue()
        with case.application.execution():
            async with case.service.authorized(token, RoutePolicy()):
                with pytest.raises(SecurityException):
                    await case.service.issue_workload_message(
                        b"body", audience="notifications", capability="notification:dispatch"
                    )


@pytest.mark.parametrize(
    "changed",
    [
        {"application_id": "other"},
        {"domain": "other"},
        {"audience": "other"},
        {"capabilities": frozenset()},
        {"expires_at": datetime.now(timezone.utc) - timedelta(seconds=1)},
    ],
)
async def test_workload_wrong_binding_and_expiry_are_rejected(security_factory, changed):
    messages = WorkloadProofs()
    async with security_factory(messages=messages) as case:
        identity = WorkloadIdentity(
            application_id=case.service.settings.application_id,
            domain="admin",
            service_id="outbox-job",
            audience="notifications",
            capabilities=frozenset({"notification:dispatch"}),
            expires_at=datetime.now(timezone.utc) + timedelta(minutes=1),
        ).model_copy(update=changed)

        async def forbidden(payload):
            pytest.fail("未验证或越权的工作负载不能进入业务")

        with pytest.raises(SecurityException):
            await case.service.run_workload_message(
                messages.add(identity),
                b"body",
                forbidden,
                audience="notifications",
                capability="notification:dispatch",
            )
        assert case.service.context.current_workload() is None


async def test_local_workload_entries_narrow_capabilities_to_requested_single_capability(
    security_factory,
):
    class MultiCapabilityWorkloads:
        async def authenticate(self, source, *, application_id, domain, capability):
            return WorkloadIdentity(
                application_id=application_id,
                domain=domain,
                service_id="multi-worker",
                audience=source,
                capabilities=frozenset({"dispatch", "purge", "websocket:invalidate"}),
                expires_at=datetime.now(timezone.utc) + timedelta(minutes=5),
            )

    messages = WorkloadProofs()
    async with security_factory(messages=messages, workloads=MultiCapabilityWorkloads()) as case:
        with case.application.execution():
            async with case.service.authorized_workload(
                "worker-source", capability="dispatch"
            ) as yielded:
                current = case.service.context.current_workload()
                assert yielded.capabilities == frozenset({"dispatch"})
                assert current.capabilities == frozenset({"dispatch"})
                with pytest.raises(SecurityException) as denied:
                    await case.service.issue_workload_message(
                        b"body", audience="worker-source", capability="purge"
                    )
                assert denied.value.error_code is SecurityErrorCodes.DENIED
                proof = await case.service.issue_workload_message(
                    b"body", audience="worker-source", capability="dispatch"
                )
                assert proof

        async def run_job():
            current = case.service.context.current_workload()
            assert current.capabilities == frozenset({"dispatch"})
            with pytest.raises(SecurityException) as denied:
                await case.service.issue_workload_message(
                    b"body", audience="worker-source", capability="purge"
                )
            assert denied.value.error_code is SecurityErrorCodes.DENIED
            return current.capabilities

        assert await case.service.run_workload(
            "worker-source", run_job, capability="dispatch"
        ) == frozenset({"dispatch"})


async def test_allowed_policies_and_policy_check_reject_cross_domain_sessions(security_factory):
    from framework.starter_security.definitions.enums.security_realm import SecurityRealm

    async with security_factory(domains=("admin", "member"), default_domain="admin") as case:
        admin_token, admin_session = await case.issue(
            domain="admin", realm=SecurityRealm.ACCOUNT, scopes=frozenset({"read"})
        )
        member_token, member_session = await case.issue(
            domain="member", realm=SecurityRealm.ACCOUNT, scopes=frozenset({"read"})
        )
        policies = {
            "default_admin": RoutePolicy(realm=SecurityRealm.ACCOUNT, scopes=("read",)),
            "explicit_admin": RoutePolicy(
                realm=SecurityRealm.ACCOUNT, scopes=("read",), domain="admin"
            ),
            "explicit_member": RoutePolicy(
                realm=SecurityRealm.ACCOUNT, scopes=("read",), domain="member"
            ),
        }
        with case.application.execution():
            async with case.service.authorized(admin_token, RoutePolicy(domain="admin")):
                assert await case.service.allowed_policies(policies) == frozenset(
                    {"default_admin", "explicit_admin"}
                )
                with pytest.raises(SecurityException) as cross:
                    await case.service._check_policy(admin_session, policies["explicit_member"])
                assert cross.value.error_code is SecurityErrorCodes.DENIED
                with pytest.raises(SecurityException) as unknown:
                    await case.service.allowed_policies({"bad": RoutePolicy(domain="ghost")})
                assert unknown.value.error_code is SecurityErrorCodes.CONFIGURATION

            async with case.service.authorized(member_token, RoutePolicy(domain="member")):
                assert await case.service.allowed_policies(policies) == frozenset(
                    {"explicit_member"}
                )
                with pytest.raises(SecurityException) as cross:
                    await case.service._check_policy(member_session, policies["default_admin"])
                assert cross.value.error_code is SecurityErrorCodes.DENIED


@pytest.mark.parametrize("bad_domain", ["", " admin ", "ghost"])
async def test_workload_domain_entries_reject_invalid_domain_with_configuration_error(
    security_factory, bad_domain
):
    messages = WorkloadProofs()
    async with security_factory(
        domains=("admin", "member"), default_domain="admin", messages=messages
    ) as case:

        async def noop(*args):
            pytest.fail("非法认证域不能进入回调")

        with pytest.raises(SecurityException) as msg_err:
            await case.service.run_workload_message(
                b"x" * 32,
                b"body",
                noop,
                audience="events",
                capability="mq:test",
                domain=bad_domain,
            )
        assert msg_err.value.error_code is SecurityErrorCodes.CONFIGURATION

        with case.application.execution():
            with pytest.raises(SecurityException) as auth_err:
                async with case.service.authorized_workload(
                    "worker", capability="mq:test", domain=bad_domain
                ):
                    pytest.fail("非法认证域不能建立本地工作负载作用域")
            assert auth_err.value.error_code is SecurityErrorCodes.CONFIGURATION

        with pytest.raises(SecurityException) as run_err:
            await case.service.run_workload("worker", noop, capability="mq:test", domain=bad_domain)
        assert run_err.value.error_code is SecurityErrorCodes.CONFIGURATION

        token, _ = await case.issue(domain="admin")
        with case.application.execution():
            with pytest.raises(SecurityException) as logout_err:
                await case.service.logout(token, domain=bad_domain)
            assert logout_err.value.error_code is SecurityErrorCodes.CONFIGURATION


@pytest.mark.parametrize("domain", ["admin", "member"])
async def test_workload_contexts_bind_identity_domain_to_log_context_and_reset_on_exit(
    security_factory, domain
):
    from framework.starter_logging.context.log_context import LogContext

    class DomainWorkloads:
        async def authenticate(self, source, *, application_id, domain, capability):
            return WorkloadIdentity(
                application_id=application_id,
                domain=domain,
                service_id="domain-worker",
                audience=source,
                capabilities=frozenset({capability}),
                expires_at=datetime.now(timezone.utc) + timedelta(minutes=5),
            )

    messages = WorkloadProofs()
    async with security_factory(
        domains=("admin", "member"),
        default_domain="admin",
        messages=messages,
        workloads=DomainWorkloads(),
    ) as case:
        LogContext.clear()
        before = LogContext.current()
        assert (before.account_id, before.realm, before.domain) == (None, None, None)

        with case.application.execution():
            async with case.service.authorized_workload(
                "worker-source", capability="dispatch", domain=domain
            ):
                inside = LogContext.current()
                assert (inside.account_id, inside.realm, inside.domain) == (
                    None,
                    "system",
                    domain,
                )
        after_local = LogContext.current()
        assert (after_local.account_id, after_local.realm, after_local.domain) == (
            None,
            None,
            None,
        )

        # 异常退出时也必须复位日志上下文。
        with pytest.raises(RuntimeError, match="workload-boom"):
            with case.application.execution():
                async with case.service.authorized_workload(
                    "worker-source", capability="dispatch", domain=domain
                ):
                    inside_err = LogContext.current()
                    assert (inside_err.account_id, inside_err.realm, inside_err.domain) == (
                        None,
                        "system",
                        domain,
                    )
                    raise RuntimeError("workload-boom")
        after_err = LogContext.current()
        assert (after_err.account_id, after_err.realm, after_err.domain) == (None, None, None)

        # 嵌套在既有日志主体内进入工作负载时，正常与异常退出后均必须恢复外层主体快照。
        outer_token = LogContext.bind_principal("outer-u", "account", "admin")
        try:
            with case.application.execution():
                async with case.service.authorized_workload(
                    "worker-source", capability="dispatch", domain=domain
                ):
                    nested = LogContext.current()
                    assert (nested.account_id, nested.realm, nested.domain) == (
                        None,
                        "system",
                        domain,
                    )
            restored = LogContext.current()
            assert (restored.account_id, restored.realm, restored.domain) == (
                "outer-u",
                "account",
                "admin",
            )
            with pytest.raises(RuntimeError, match="nested-boom"):
                with case.application.execution():
                    async with case.service.authorized_workload(
                        "worker-source", capability="dispatch", domain=domain
                    ):
                        raise RuntimeError("nested-boom")
            restored_err = LogContext.current()
            assert (restored_err.account_id, restored_err.realm, restored_err.domain) == (
                "outer-u",
                "account",
                "admin",
            )
        finally:
            LogContext.reset(outer_token)

        async def run_local_task():
            current = LogContext.current()
            return (current.account_id, current.realm, current.domain)

        assert await case.service.run_workload(
            "worker-source", run_local_task, capability="dispatch", domain=domain
        ) == (None, "system", domain)
        after_run = LogContext.current()
        assert (after_run.account_id, after_run.realm, after_run.domain) == (None, None, None)

        async def fail_local_task():
            current = LogContext.current()
            assert (current.account_id, current.realm, current.domain) == (None, "system", domain)
            raise RuntimeError("run-workload-boom")

        with pytest.raises(RuntimeError, match="run-workload-boom"):
            await case.service.run_workload(
                "worker-source", fail_local_task, capability="dispatch", domain=domain
            )
        after_run_err = LogContext.current()
        assert (after_run_err.account_id, after_run_err.realm, after_run_err.domain) == (
            None,
            None,
            None,
        )

        msg_identity = WorkloadIdentity(
            application_id=case.service.settings.application_id,
            domain=domain,
            service_id="msg-worker",
            audience="notifications",
            capabilities=frozenset({"notification:dispatch"}),
            expires_at=datetime.now(timezone.utc) + timedelta(minutes=5),
        )
        proof = messages.add(msg_identity)

        async def run_message_task(payload):
            assert payload == b"body"
            current = LogContext.current()
            return (current.account_id, current.realm, current.domain)

        assert await case.service.run_workload_message(
            proof,
            b"body",
            run_message_task,
            audience="notifications",
            capability="notification:dispatch",
            domain=domain,
        ) == (None, "system", domain)
        after_msg = LogContext.current()
        assert (after_msg.account_id, after_msg.realm, after_msg.domain) == (None, None, None)

        fail_proof = messages.add(msg_identity)

        async def fail_message_task(payload):
            current = LogContext.current()
            assert (current.account_id, current.realm, current.domain) == (None, "system", domain)
            raise RuntimeError("run-workload-message-boom")

        with pytest.raises(RuntimeError, match="run-workload-message-boom"):
            await case.service.run_workload_message(
                fail_proof,
                b"body",
                fail_message_task,
                audience="notifications",
                capability="notification:dispatch",
                domain=domain,
            )
        after_msg_err = LogContext.current()
        assert (after_msg_err.account_id, after_msg_err.realm, after_msg_err.domain) == (
            None,
            None,
            None,
        )
