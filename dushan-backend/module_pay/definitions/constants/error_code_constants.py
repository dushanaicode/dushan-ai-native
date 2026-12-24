from framework.common.exception import ErrorCode, error_code


@error_code
class ErrorCodeConstants:
    NOT_FOUND = ErrorCode(
        code=1_006_001_000, description="支付记录不存在或不可见", message_key="pay.error.not_found"
    )
    VERSION_CONFLICT = ErrorCode(
        code=1_006_001_001,
        description="记录已更新，请刷新后再操作",
        message_key="pay.error.version_conflict",
    )
    KEY_CONFLICT = ErrorCode(
        code=1_006_001_002,
        description="同一请求键对应的内容不一致",
        message_key="pay.error.key_conflict",
    )
    RESULT_UNKNOWN = ErrorCode(
        code=1_006_001_003,
        description="处理结果未明，请先查询原单",
        message_key="pay.error.result_unknown",
    )
    APP_DISABLED = ErrorCode(
        code=1_006_002_000, description="支付应用已停用", message_key="pay.error.app_disabled"
    )
    CHANNEL_UNAVAILABLE = ErrorCode(
        code=1_006_002_001,
        description="支付渠道不可用",
        message_key="pay.error.channel_unavailable",
    )
    BINDING_INVALID = ErrorCode(
        code=1_006_002_002, description="支付渠道绑定无效", message_key="pay.error.binding_invalid"
    )
    ENVIRONMENT_DENIED = ErrorCode(
        code=1_006_002_003,
        description="当前环境不允许该操作",
        message_key="pay.error.environment_denied",
    )
    PRODUCT_ALREADY_BOUND = ErrorCode(
        code=1_006_002_004,
        description="这个应用已经绑定过该支付产品",
        message_key="pay.error.product_already_bound",
    )
    INVALID_AMOUNT = ErrorCode(
        code=1_006_003_000, description="金额或币种无效", message_key="pay.error.invalid_amount"
    )
    ORDER_EXPIRED = ErrorCode(
        code=1_006_003_001, description="订单已过期", message_key="pay.error.order_expired"
    )
    NOT_PAYABLE = ErrorCode(
        code=1_006_003_002, description="订单当前不可支付", message_key="pay.error.not_payable"
    )
    ATTEMPT_ACTIVE = ErrorCode(
        code=1_006_003_003,
        description="已有未结束的支付尝试",
        message_key="pay.error.attempt_active",
    )
    NOT_CANCELLABLE = ErrorCode(
        code=1_006_003_004, description="订单当前不可取消", message_key="pay.error.not_cancellable"
    )
    REVIEW_REQUIRED = ErrorCode(
        code=1_006_003_005, description="资金记录需要复核", message_key="pay.error.review_required"
    )
    NOT_REFUNDABLE = ErrorCode(
        code=1_006_004_000, description="订单不可退款", message_key="pay.error.not_refundable"
    )
    REFUND_EXISTS = ErrorCode(
        code=1_006_004_001,
        description="该笔收款已有退款记录",
        message_key="pay.error.refund_exists",
    )
    RETRY_DENIED = ErrorCode(
        code=1_006_004_002, description="当前不可重试退款", message_key="pay.error.retry_denied"
    )
    NOTICE_RETRY_DENIED = ErrorCode(
        code=1_006_004_003,
        description="通知当前不可重排",
        message_key="pay.error.notice_retry_denied",
    )
    PROTOCOL_INVALID = ErrorCode(
        code=1_006_005_000, description="渠道协议校验失败", message_key="pay.error.protocol_invalid"
    )
    PROVIDER_UNAVAILABLE = ErrorCode(
        code=1_006_005_001,
        description="支付机构暂不可用",
        message_key="pay.error.provider_unavailable",
    )
    PROVIDER_REJECTED = ErrorCode(
        code=1_006_005_002,
        description="支付机构已明确拒绝请求",
        message_key="pay.error.provider_rejected",
    )
    FACT_MISMATCH = ErrorCode(
        code=1_006_005_003,
        description="资金事实与原记录不符",
        message_key="pay.error.fact_mismatch",
    )
    MEMBER_UNAVAILABLE = ErrorCode(
        code=1_006_006_000,
        description="会员不存在或已停用",
        message_key="pay.error.member_unavailable",
    )
    DEMO_CONFLICT = ErrorCode(
        code=1_006_006_001,
        description="示例订单与支付订单关联冲突",
        message_key="pay.error.demo_conflict",
    )
    MOCK_MARK_DENIED = ErrorCode(
        code=1_006_006_002,
        description="当前尝试不可标记为模拟已支付",
        message_key="pay.error.mock_mark_denied",
    )
