from collections.abc import Mapping
from contextlib import AbstractAsyncContextManager
from typing import Any, Protocol, runtime_checkable

from framework.starter_security.public import (
    WorkloadIdentity,
)


@runtime_checkable
class SystemWorkloadService(Protocol):
    async def authenticate(
        self, source: str, *, application_id: str, domain: str, capability: str
    ) -> WorkloadIdentity: ...

    def scope(self, capability: str) -> AbstractAsyncContextManager[None]: ...

    def get_capability(self, capability: str) -> Mapping[str, Any] | None: ...

    def is_protected_resource(self, resource: str) -> bool: ...
