from framework.common.exception import (
    IllegalArgumentException,
)
from framework.starter_di.public import (
    util,
)
from framework.starter_websocket.public import (
    SocketTarget,
    SocketTargetKind,
)

_UNSET = object()


@util
class WebSocketSessionUtils:
    @staticmethod
    def _require_identifier(value: object, name: str) -> str:
        if not isinstance(value, str) or not value or value != value.strip():
            raise IllegalArgumentException(msg=f"WebSocket 目标 {name} 不能为空")
        return value

    def target(self, member_id: object = _UNSET, client_id: object = _UNSET) -> SocketTarget:
        """构造 Infra 受众的 WebSocket 目标；定向缺少有效标识时拒绝，不降级为整组广播。"""
        if client_id is not _UNSET:
            if member_id is not _UNSET:
                raise IllegalArgumentException(msg="WebSocket 目标不能同时指定连接和用户")
            resolved_client = self._require_identifier(client_id, "client_id")
            return SocketTarget(
                kind=SocketTargetKind.CLIENT,
                audience="infra",
                client_id=resolved_client,
            )
        if member_id is not _UNSET:
            resolved_member = self._require_identifier(member_id, "member_id")
            return SocketTarget(
                kind=SocketTargetKind.MEMBER,
                audience="infra",
                member_id=resolved_member,
            )
        return SocketTarget(
            kind=SocketTargetKind.AUDIENCE,
            audience="infra",
        )
