from types import SimpleNamespace
from unittest.mock import AsyncMock

import pytest

from framework.common.enums import UserTypeEnum
from framework.common.exception import IllegalArgumentException
from framework.starter_websocket.public import SocketTarget, SocketTargetKind
from module_infra.controller.admin.websocket.vo.websocket_message_vo import WebsocketMessageVO
from module_infra.service.websocket.websocket_service_impl import WebSocketServiceImpl
from module_infra.util.websocket.websocket_session_utils import WebSocketSessionUtils

pytestmark = pytest.mark.unit


def _make_service():
    service = WebSocketServiceImpl()
    service.native = SimpleNamespace(
        send=AsyncMock(return_value=SimpleNamespace(delivered=1)),
        online=AsyncMock(return_value=[]),
    )
    service.targets = WebSocketSessionUtils()
    return service


@pytest.mark.parametrize(
    "invalid_user_id",
    [None, "", "   ", "None", 0, -1, True, False, "01", " 42 ", 1 << 63],
)
async def test_targeted_user_send_rejects_empty_and_invalid_user_ids_before_delivery(
    invalid_user_id,
):
    """定向发送在字符串化前拒绝空值与非法用户编号，既不投递也不广播。"""
    service = _make_service()
    message = WebsocketMessageVO(type="notice", payload={"content": "hello"})

    with pytest.raises(IllegalArgumentException):
        await service.send_message_by_user_id(invalid_user_id, message)

    with pytest.raises(IllegalArgumentException):
        await service.send_to_user(UserTypeEnum.ADMIN.code, invalid_user_id, message)

    service.native.send.assert_not_awaited()


@pytest.mark.parametrize("invalid_session_id", [None, "", "   ", " conn-1 "])
async def test_targeted_session_send_rejects_empty_and_invalid_session_ids(invalid_session_id):
    """按连接定向发送拒绝空连接标识，绝不触发底层发送或广播。"""
    service = _make_service()
    message = WebsocketMessageVO(type="notice", payload={"content": "hello"})

    with pytest.raises(IllegalArgumentException):
        await service.send_object_message(invalid_session_id, "notice", message)
    with pytest.raises(IllegalArgumentException):
        await service.send_message(invalid_session_id, "notice", "hello")

    service.native.send.assert_not_awaited()


@pytest.mark.parametrize(
    "kwargs",
    [
        {"member_id": None},
        {"member_id": ""},
        {"member_id": "   "},
        {"client_id": None},
        {"client_id": ""},
        {"client_id": "   "},
        {"client_id": "conn-1", "member_id": None},
        {"client_id": "conn-1", "member_id": "42"},
    ],
)
def test_session_utils_target_rejects_explicit_empty_identifiers_without_broadcasting(kwargs):
    """显式传入空定向目标时工具层直接拒绝，不得降级为 AUDIENCE 广播。"""
    utils = WebSocketSessionUtils()
    with pytest.raises(IllegalArgumentException):
        utils.target(**kwargs)


@pytest.mark.parametrize(
    "invalid_user_type", [None, 0, UserTypeEnum.MEMBER.code, UserTypeEnum.CLIENT.code, True, "2"]
)
async def test_websocket_admin_only_methods_reject_non_admin_user_types(invalid_user_type):
    """管理端连接定向与查询入口仅接受整数管理员类型。"""
    service = _make_service()
    message = WebsocketMessageVO(type="notice", payload={"content": "hello"})

    with pytest.raises(IllegalArgumentException):
        await service.send_to_user(invalid_user_type, 42, message)
    with pytest.raises(IllegalArgumentException):
        await service.send_message_by_user_type(invalid_user_type, message)
    if invalid_user_type is not None:
        with pytest.raises(IllegalArgumentException):
            await service.get_session_list(user_type=invalid_user_type)

    service.native.send.assert_not_awaited()
    service.native.online.assert_not_awaited()


@pytest.mark.parametrize("invalid_user_id", ["", "   ", "None", 0, -1, True, False, "01"])
async def test_get_session_list_rejects_invalid_non_none_user_id_filter(invalid_user_id):
    """在线会话查询允许省略 user_id 查全部，但拒绝显式非法 user_id。"""
    service = _make_service()
    with pytest.raises(IllegalArgumentException):
        await service.get_session_list(user_id=invalid_user_id)
    service.native.online.assert_not_awaited()


async def test_valid_targeted_sends_explicit_broadcast_and_unfiltered_queries_preserved():
    """合法定向发送、显式广播与无筛选在线查询保持原有受众与目标语义。"""
    service = _make_service()
    message = WebsocketMessageVO(type="notice", payload={"content": "ok"})

    await service.send_message_by_user_id(42, message)
    assert service.native.send.await_args.args[0] == SocketTarget(
        kind=SocketTargetKind.MEMBER, audience="infra", member_id="42"
    )

    await service.send_to_user(UserTypeEnum.ADMIN.code, 9007199254740993, message)
    assert service.native.send.await_args.args[0] == SocketTarget(
        kind=SocketTargetKind.MEMBER, audience="infra", member_id="9007199254740993"
    )

    session_id = "a" * 32
    await service.send_message(session_id, "notice", "hi")
    assert service.native.send.await_args.args[0] == SocketTarget(
        kind=SocketTargetKind.CLIENT, audience="infra", client_id=session_id
    )

    await service.broadcast_message("notice", "all")
    assert service.native.send.await_args.args[0] == SocketTarget(
        kind=SocketTargetKind.AUDIENCE, audience="infra"
    )

    await service.send_message_by_user_type(UserTypeEnum.ADMIN.code, message)
    assert service.native.send.await_args.args[0] == SocketTarget(
        kind=SocketTargetKind.AUDIENCE, audience="infra"
    )

    await service.get_session_list()
    assert service.native.online.await_args.args[0] == SocketTarget(
        kind=SocketTargetKind.AUDIENCE, audience="infra"
    )

    await service.get_session_list(user_type=UserTypeEnum.ADMIN.code)
    assert service.native.online.await_args.args[0] == SocketTarget(
        kind=SocketTargetKind.AUDIENCE, audience="infra"
    )

    await service.get_session_list(user_id=42)
    assert service.native.online.await_args.args[0] == SocketTarget(
        kind=SocketTargetKind.MEMBER, audience="infra", member_id="42"
    )
