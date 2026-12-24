from framework.common.exception import ErrorCode, error_code


@error_code
class ErrorCodeConstants:
    PEER_UNAVAILABLE = ErrorCode(
        code=1_005_001_000,
        description="无法与该员工发起单聊",
        message_key="im.conversation.peer_unavailable",
    )
    CONVERSATION_UNAVAILABLE = ErrorCode(
        code=1_005_001_001, description="会话不可用", message_key="im.conversation.unavailable"
    )
    REQUEST_ID_CONFLICT = ErrorCode(
        code=1_005_002_000,
        description="该请求编号已用于其他内容",
        message_key="im.message.request_id_conflict",
    )
    CONFIG_CONFLICT = ErrorCode(
        code=1_005_004_000,
        description="IM 配置已更新，请核对最新配置后重新保存",
        message_key="im.config.conflict",
    )
    STATE_CONFLICT = ErrorCode(
        code=1_005_003_000,
        description="接待状态已变化，请刷新",
        message_key="im.service.state_conflict",
    )
    NOT_HEAD = ErrorCode(
        code=1_005_003_001,
        description="当前方式不允许领取或该会员已非队首",
        message_key="im.service.not_head",
    )
    AGENT_UNAVAILABLE = ErrorCode(
        code=1_005_003_002,
        description="客服不可用或接待名额已满",
        message_key="im.service.agent_unavailable",
    )
    LEASE_EXPIRED = ErrorCode(
        code=1_005_003_003,
        description="在岗状态已失效，请重新上线",
        message_key="im.service.lease_expired",
    )
