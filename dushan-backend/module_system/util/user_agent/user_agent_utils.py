from __future__ import annotations

import re

from user_agents import parse as _parse_raw_user_agent

from module_system.framework.user_agent.model.user_agent_info import UserAgentInfo

_LEADING_PRODUCT_RE = re.compile(
    r"^([A-Za-z0-9][A-Za-z0-9._+-]*)/([A-Za-z0-9][A-Za-z0-9._+-]*)(?=$|[\s(])"
)
_GENERIC_DEVICE_MODELS = frozenset(
    {
        "Other",
        "Smartphone",
        "Tablet",
        "Feature Phone",
        "Generic Smartphone",
        "Generic Tablet",
        "Generic Feature Phone",
    }
)


class UserAgentUtils:
    """User-Agent 解析工具。"""

    @staticmethod
    def _extract_device_model(agent) -> str | None:
        if not (agent.is_mobile or agent.is_tablet):
            return None
        if agent.device.brand == "Generic":
            return None
        for candidate in (agent.device.model, agent.device.family):
            if candidate and candidate not in _GENERIC_DEVICE_MODELS:
                return candidate
        return None

    @staticmethod
    def parse_user_agent_info(raw: str | None) -> UserAgentInfo:
        """解析 User-Agent，一次给出客户端名/版本、系统名/版本及手机或平板型号。"""
        if not raw:
            return UserAgentInfo()
        text = raw.strip()
        if not text:
            return UserAgentInfo()
        agent = _parse_raw_user_agent(text)

        if agent.browser.family != "Other":
            client_name = agent.browser.family
            client_version = agent.browser.version_string
        else:
            matched = _LEADING_PRODUCT_RE.match(text)
            if matched:
                client_name, client_version = matched.group(1), matched.group(2)
            else:
                client_name, client_version = "", ""

        if agent.os.family != "Other":
            os_name = agent.os.family
            os_version = agent.os.version_string
        else:
            os_name, os_version = "", ""

        return UserAgentInfo(
            client_name=client_name,
            client_version=client_version,
            os_name=os_name,
            os_version=os_version,
            device_model=UserAgentUtils._extract_device_model(agent),
        )
