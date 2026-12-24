class WebSocketConstants:
    """消息声明、线协议与失效授权共用的固定取值。"""

    TYPE_PATTERN = r"^[a-z][a-z0-9]*(?:-[a-z0-9]+)*$"
    AUDIENCE_PATTERN = r"^[a-z][a-z0-9-]{0,63}$"
    BUILTIN_TYPES = frozenset({"ping", "pong", "error", "connect"})
    INVALIDATE_CAPABILITY = "websocket:invalidate"
    CLOSE_CODE_NOT_PROVIDED = 1005

    CREDENTIAL_HEADERS = frozenset(
        {
            "authorization",
            "ximgatewaytoken",
            "xauthorization",
            "proxyauthorization",
            "xforwardedauthorization",
            "xauthtoken",
            "authtoken",
            "refreshtoken",
            "xrefreshtoken",
            "token",
            "accesstoken",
            "xtoken",
            "xaccesstoken",
        }
    )

    @classmethod
    def credential_header(cls, name: str) -> bool:
        return name.lower().replace("-", "").replace("_", "") in cls.CREDENTIAL_HEADERS
