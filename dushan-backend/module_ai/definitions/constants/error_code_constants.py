from framework.common.exception import ErrorCode, error_code


@error_code
class ErrorCodeConstants:
    PROVIDER_NOT_EXISTS = ErrorCode(
        code=1_009_001_000,
        description="供应商不存在",
        message_key="ai.error.provider_not_exists",
    )
    PROVIDER_CODE_EXISTS = ErrorCode(
        code=1_009_001_001,
        description="供应商编码已存在",
        message_key="ai.error.provider_code_exists",
    )
    CREDENTIAL_UNAVAILABLE = ErrorCode(
        code=1_009_001_002,
        description="供应商凭据不可用",
        message_key="ai.error.credential_unavailable",
    )
    PROVIDER_DISABLED = ErrorCode(
        code=1_009_001_003,
        description="供应商已停用",
        message_key="ai.error.provider_disabled",
    )
    MODEL_NOT_EXISTS = ErrorCode(
        code=1_009_002_000,
        description="模型不存在",
        message_key="ai.error.model_not_exists",
    )
    MODEL_EXISTS = ErrorCode(
        code=1_009_002_001,
        description="该供应商中已存在此模型",
        message_key="ai.error.model_exists",
    )
    MODEL_DISABLED = ErrorCode(
        code=1_009_002_002,
        description="模型已停用",
        message_key="ai.error.model_disabled",
    )
    TOOL_DISABLED = ErrorCode(
        code=1_009_003_000,
        description="接口未开启或定义已变化",
        message_key="ai.error.tool_disabled",
    )
    TOOL_LOCKED = ErrorCode(
        code=1_009_003_001,
        description="该接口已锁定，无法启用",
        message_key="ai.error.tool_locked",
    )
    UNSUPPORTED_ROUTE = ErrorCode(
        code=1_009_003_002,
        description="不支持此接口或投影字段",
        message_key="ai.error.unsupported_route",
    )
    ACK_REQUIRED = ErrorCode(
        code=1_009_003_003,
        description="请逐项核对所有不建议开启的接口",
        message_key="ai.error.ack_required",
    )
    READ_ONLY = ErrorCode(
        code=1_009_003_004,
        description="当前模式不允许写操作",
        message_key="ai.error.read_only",
    )
    CATALOG_CHANGED = ErrorCode(
        code=1_009_003_005,
        description="接口目录已变化，请重新加载",
        message_key="ai.error.catalog_changed",
    )
    CONVERSATION_NOT_EXISTS = ErrorCode(
        code=1_009_004_000,
        description="对话不存在",
        message_key="ai.error.conversation_not_exists",
    )
    TURN_NOT_EXISTS = ErrorCode(
        code=1_009_004_001,
        description="消息不存在",
        message_key="ai.error.turn_not_exists",
    )
    TURN_BUSY = ErrorCode(
        code=1_009_004_002,
        description="当前对话仍有未完成操作",
        message_key="ai.error.turn_busy",
    )
    REQUEST_CONFLICT = ErrorCode(
        code=1_009_004_003,
        description="请求标识与原内容不一致",
        message_key="ai.error.request_conflict",
    )
    REQUEST_EXISTS = ErrorCode(
        code=1_009_004_004,
        description="请求已受理，请查询原结果",
        message_key="ai.error.request_exists",
    )
    SESSION_CHANGED = ErrorCode(
        code=1_009_004_005,
        description="当前会话或授权已变化",
        message_key="ai.error.session_changed",
    )
    DELETE_PENDING = ErrorCode(
        code=1_009_004_006,
        description="请先处理待确认操作，再删除对话",
        message_key="ai.error.delete_pending",
    )
    ACTION_NOT_EXISTS = ErrorCode(
        code=1_009_005_000,
        description="待确认操作不存在",
        message_key="ai.error.action_not_exists",
    )
    ACTION_EXPIRED = ErrorCode(
        code=1_009_005_001,
        description="操作已过期",
        message_key="ai.error.action_expired",
    )
    ACTION_MISMATCH = ErrorCode(
        code=1_009_005_002,
        description="操作内容已变化，请重新发起",
        message_key="ai.error.action_mismatch",
    )
    ACTION_DECIDED = ErrorCode(
        code=1_009_005_003,
        description="操作已有决定，请查看原结果",
        message_key="ai.error.action_decided",
    )
    RESULT_UNKNOWN = ErrorCode(
        code=1_009_005_004,
        description="结果待核实，请勿重复执行",
        message_key="ai.error.result_unknown",
    )
    CONFIG_INVALID = ErrorCode(
        code=1_009_006_000,
        description="运行配置缺失或不合法",
        message_key="ai.error.config_invalid",
    )
    AI_DISABLED = ErrorCode(
        code=1_009_006_001,
        description="对话已关闭",
        message_key="ai.error.ai_disabled",
    )
    VERSION_CONFLICT = ErrorCode(
        code=1_009_006_002,
        description="数据已更新，请重新加载",
        message_key="ai.error.version_conflict",
    )
