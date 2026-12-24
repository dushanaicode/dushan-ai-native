from dataclasses import dataclass
from typing import ClassVar

from starlette.types import Scope

from framework.starter_logging.context.log_context import LogContext


@dataclass(slots=True)
class HttpObservation:
    """本次 HTTP 的安全计数与日志身份投影，不保存正文、头或原始异常。"""

    KEY: ClassVar[str] = "dushan.http_observation"
    WORKLOAD_REALM: ClassVar[str] = "system"
    request_id: str | None = None
    status: int | None = None
    business_code: int | None = None
    body_bytes: int = 0
    complete: bool = False
    disconnected: bool = False
    cancelled: bool = False
    failed: bool = False
    failure_recorded: bool = False
    log_context: LogContext | None = None

    @classmethod
    def find(cls, scope: Scope) -> "HttpObservation | None":
        return scope.get("state", {}).get(cls.KEY)

    @classmethod
    def project_caller_subject(
        cls, context: LogContext
    ) -> tuple[str | None, str | None, str | None]:
        """将日志上下文投影为 HTTP 调用方审计主体；内部工作负载上下文按匿名调用方投影。"""
        if context.account_id is None and context.realm == cls.WORKLOAD_REALM:
            return None, None, None
        return context.account_id, context.domain, context.realm

    @property
    def outcome(self) -> str:
        if self.failed:
            return "failed_after_response" if self.complete else "interrupted"
        if self.complete:
            return "completed"
        if self.disconnected:
            return "disconnected"
        if self.cancelled:
            return "cancelled"
        return "incomplete"
