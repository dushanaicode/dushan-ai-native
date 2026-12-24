from framework.common.exception.core.error_code import ErrorCode
from framework.common.exception.registry.error_code_decorator import error_code


@error_code
class AiErrorCodes:
    """模型协议、引擎限额与工具调用错误。"""

    PROTOCOL_UNAVAILABLE = ErrorCode(
        code=1_022_000,
        description="模型协议未注册",
        message_key="starter_ai.error.protocol_unavailable",
    )
    DESTINATION_DENIED = ErrorCode(
        code=1_022_001,
        description="模型地址不符合出站策略",
        message_key="starter_ai.error.destination_denied",
    )
    UPSTREAM_FAILED = ErrorCode(
        code=1_022_002,
        description="暂时连不上模型服务，请稍后再试；一直出现时，请管理员检查接口地址",
        message_key="starter_ai.error.upstream_failed",
    )
    INVALID_STREAM = ErrorCode(
        code=1_022_003,
        description="模型响应不完整或格式错误",
        message_key="starter_ai.error.invalid_stream",
    )
    TIMEOUT = ErrorCode(
        code=1_022_004, description="请求超过时限", message_key="starter_ai.error.timeout"
    )
    LIMIT_REACHED = ErrorCode(
        code=1_022_005,
        description="本次对话已达到调用上限",
        message_key="starter_ai.error.limit_reached",
    )
    CONTEXT_TOO_LARGE = ErrorCode(
        code=1_022_006,
        description="输入过长，请缩小查询范围",
        message_key="starter_ai.error.context_too_large",
    )
    INVALID_TOOL_CALL = ErrorCode(
        code=1_022_007,
        description="工具或参数无效",
        message_key="starter_ai.error.invalid_tool_call",
    )
    TOOL_FAILED = ErrorCode(
        code=1_022_008, description="原接口调用失败", message_key="starter_ai.error.tool_failed"
    )
    RESULT_TOO_LARGE = ErrorCode(
        code=1_022_009,
        description="结果过大，请缩小查询范围",
        message_key="starter_ai.error.result_too_large",
    )
    ENGINE_UNAVAILABLE = ErrorCode(
        code=1_022_010, description="引擎未就绪", message_key="starter_ai.error.engine_unavailable"
    )
    REGISTRATION_CONFLICT = ErrorCode(
        code=1_022_011,
        description="组件注册冲突",
        message_key="starter_ai.error.registration_conflict",
    )
    NO_CHANGES = ErrorCode(
        code=1_022_012,
        description="提交内容和现有内容完全相同，不会有任何改动；如果没有对应的字段，请直接告诉员工这里改不了。",
        message_key="starter_ai.error.no_changes",
    )
    UNVERIFIED_VALUE = ErrorCode(
        code=1_022_013,
        description="{0}的内容不是员工提供的，也没有查到，请先问员工。",
        message_key="starter_ai.error.unverified_value",
    )
    UPSTREAM_DENIED = ErrorCode(
        code=1_022_014,
        description="模型服务拒绝了密钥，请管理员检查供应商的密钥和权限",
        message_key="starter_ai.error.upstream_denied",
    )
    UPSTREAM_LIMITED = ErrorCode(
        code=1_022_015,
        description="模型服务余额不足或请求太频繁，请稍后再试；一直出现时，请管理员检查供应商账户",
        message_key="starter_ai.error.upstream_limited",
    )
    UPSTREAM_REJECTED = ErrorCode(
        code=1_022_016,
        description="模型服务不接受这次请求，请管理员检查接口地址和模型名称",
        message_key="starter_ai.error.upstream_rejected",
    )
    UNREAD_CLEAR = ErrorCode(
        code=1_022_017,
        description="没有读到{0}原来的内容，不能清空。不需要改的字段不要传；确实要清空时，先查询这条记录。",
        message_key="starter_ai.error.unread_clear",
    )
    UNREAD_LIST = ErrorCode(
        code=1_022_018,
        description="{0}没有完整读到，整组提交会删掉没读到的几项。不需要改的字段不要传；要改时先查这条记录的详情，还是读不全，就请员工到对应页面修改。",
        message_key="starter_ai.error.unread_list",
    )
    UNREAD_TARGET = ErrorCode(
        code=1_022_019,
        description="还没查到要修改的这条记录，员工看不出改的是谁。请先查找并调用“{0}”查到它，再提交。",
        message_key="starter_ai.error.unread_target",
    )
