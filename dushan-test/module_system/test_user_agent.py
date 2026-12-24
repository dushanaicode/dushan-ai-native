import ast
from pathlib import Path

import pytest

from module_system.util.user_agent.user_agent_utils import UserAgentUtils

DESKBASE_WIN_UA = "DushanDeskBase/0.1.0 (Windows NT 10.0; Win64; x64)"
DESKBASE_LINUX_UA = "DushanDeskBase/0.1.0 (X11; Linux x86_64)"
FORK_MAC_UA = "CustomDesktop/2.3.4 (Macintosh; Intel Mac OS X 14_5)"
HEADLESS_CHROME_UA = (
    "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
    "(KHTML, like Gecko) HeadlessChrome/131.0.0.0 Safari/537.36"
)
IPHONE_UA = (
    "Mozilla/5.0 (iPhone; CPU iPhone OS 18_1 like Mac OS X) AppleWebKit/605.1.15 "
    "(KHTML, like Gecko) Version/18.1 Mobile/15E148 Safari/604.1"
)
IPAD_UA = (
    "Mozilla/5.0 (iPad; CPU OS 17_4 like Mac OS X) AppleWebKit/605.1.15 "
    "(KHTML, like Gecko) Version/17.4 Mobile/15E148 Safari/604.1"
)
ANDROID_GENERIC_UA = (
    "Mozilla/5.0 (Linux; Android 14) AppleWebKit/537.36 "
    "(KHTML, like Gecko) Chrome/131.0.0.0 Mobile Safari/537.36"
)

pytestmark = pytest.mark.unit


def test_parse_deskbase_and_derived_desktop_user_agents():
    win = UserAgentUtils.parse_user_agent_info(DESKBASE_WIN_UA)
    assert win.client_name == "DushanDeskBase"
    assert win.client_version == "0.1.0"
    assert win.os_name == "Windows"
    assert win.os_version == "10"
    assert win.device_model is None
    assert win.browser == "DushanDeskBase 0.1.0"
    assert win.os == "Windows 10"
    assert win.device_name == "DushanDeskBase · Windows 10"

    linux = UserAgentUtils.parse_user_agent_info(DESKBASE_LINUX_UA)
    assert linux.client_name == "DushanDeskBase"
    assert linux.client_version == "0.1.0"
    assert linux.os_name == "Linux"
    assert linux.os_version == ""
    assert linux.device_model is None
    assert linux.device_name == "DushanDeskBase · Linux"

    fork = UserAgentUtils.parse_user_agent_info(FORK_MAC_UA)
    assert fork.client_name == "CustomDesktop"
    assert fork.client_version == "2.3.4"
    assert fork.os_name == "Mac OS X"
    assert fork.os_version == "14.5"
    assert fork.device_model is None
    assert fork.browser == "CustomDesktop 2.3.4"
    assert fork.os == "Mac OS X 14.5"
    assert fork.device_name == "CustomDesktop · Mac OS X 14"


def test_parse_node_user_agent_is_unknown():
    parsed = UserAgentUtils.parse_user_agent_info("node")
    assert parsed.client_name == ""
    assert parsed.client_version == ""
    assert parsed.os_name == ""
    assert parsed.os_version == ""
    assert parsed.device_model is None
    assert parsed.browser == ""
    assert parsed.os == ""
    assert parsed.device_name is None


def test_parse_headless_chrome_user_agent():
    parsed = UserAgentUtils.parse_user_agent_info(HEADLESS_CHROME_UA)
    assert parsed.client_name == "HeadlessChrome"
    assert parsed.client_version == "131.0.0"
    assert parsed.os_name == "Windows"
    assert parsed.os_version == "10"
    assert parsed.device_model is None
    assert parsed.browser == "HeadlessChrome 131.0.0"
    assert parsed.os == "Windows 10"
    assert parsed.device_name == "HeadlessChrome · Windows 10"


@pytest.mark.parametrize("raw", [None, "", "   "])
def test_parse_empty_user_agent(raw):
    parsed = UserAgentUtils.parse_user_agent_info(raw)
    assert parsed.client_name == ""
    assert parsed.client_version == ""
    assert parsed.os_name == ""
    assert parsed.os_version == ""
    assert parsed.device_model is None
    assert parsed.browser == ""
    assert parsed.os == ""
    assert parsed.device_name is None


def test_parse_iphone_and_mobile_tablet_user_agents():
    iphone = UserAgentUtils.parse_user_agent_info(IPHONE_UA)
    assert iphone.client_name == "Mobile Safari"
    assert iphone.client_version == "18.1"
    assert iphone.os_name == "iOS"
    assert iphone.os_version == "18.1"
    assert iphone.device_model == "iPhone"
    assert iphone.browser == "Mobile Safari 18.1"
    assert iphone.os == "iOS 18.1"
    assert iphone.device_name == "iPhone · iOS 18"

    ipad = UserAgentUtils.parse_user_agent_info(IPAD_UA)
    assert ipad.device_model == "iPad"
    assert ipad.device_name == "iPad · iOS 17"

    generic_android = UserAgentUtils.parse_user_agent_info(ANDROID_GENERIC_UA)
    assert generic_android.device_model is None
    assert generic_android.device_name == "Chrome Mobile · Android 14"


def test_user_agent_utils_and_info_follow_single_class_layout():
    """旧 user_agent.py 已移除，工具类与数据类分文件单类定义且无模块级函数。"""
    backend_root = Path(__file__).resolve().parents[2] / "dushan-backend" / "module_system"
    assert not (backend_root / "util" / "user_agent.py").exists()

    utils_tree = ast.parse(
        (backend_root / "util" / "user_agent" / "user_agent_utils.py").read_text(encoding="utf-8")
    )
    assert [node.name for node in utils_tree.body if isinstance(node, ast.ClassDef)] == [
        "UserAgentUtils"
    ]
    assert [
        node.name
        for node in utils_tree.body
        if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef))
    ] == []

    info_tree = ast.parse(
        (backend_root / "framework" / "user_agent" / "model" / "user_agent_info.py").read_text(
            encoding="utf-8"
        )
    )
    assert [node.name for node in info_tree.body if isinstance(node, ast.ClassDef)] == [
        "UserAgentInfo"
    ]
    assert [
        node.name
        for node in info_tree.body
        if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef))
    ] == []
