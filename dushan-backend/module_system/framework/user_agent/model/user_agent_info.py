from __future__ import annotations

from dataclasses import dataclass


@dataclass(frozen=True, slots=True)
class UserAgentInfo:
    """解析后的客户端、系统与移动设备型号信息。"""

    client_name: str = ""
    client_version: str = ""
    os_name: str = ""
    os_version: str = ""
    device_model: str | None = None

    @property
    def browser(self) -> str:
        return f"{self.client_name} {self.client_version}".strip()

    @property
    def os(self) -> str:
        return f"{self.os_name} {self.os_version}".strip()

    @property
    def os_major(self) -> str:
        if not self.os_name:
            return ""
        if not self.os_version:
            return self.os_name
        return f"{self.os_name} {self.os_version.split('.', 1)[0]}"

    @property
    def device_name(self) -> str | None:
        primary = self.device_model or self.client_name
        parts = [part for part in (primary, self.os_major) if part]
        return " · ".join(parts) if parts else None

    @property
    def device_key(self) -> tuple[str, str, str]:
        return (
            (self.device_model or "").casefold(),
            self.client_name.casefold(),
            self.os_name.casefold(),
        )
