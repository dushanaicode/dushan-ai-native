from framework.common.exception import ErrorCode, error_code


@error_code
class ErrorCodeConstants:
    NOT_FOUND = ErrorCode(
        code=1_008_001_000,
        description="交易记录不存在或不可见",
        message_key="trade.error.not_found",
    )
    VERSION_CONFLICT = ErrorCode(
        code=1_008_001_001,
        description="记录已更新，请刷新后重试",
        message_key="trade.error.version_conflict",
    )
    KEY_CONFLICT = ErrorCode(
        code=1_008_001_002,
        description="同一请求键对应的内容不一致",
        message_key="trade.error.key_conflict",
    )
    RESULT_UNKNOWN = ErrorCode(
        code=1_008_001_003,
        description="处理结果未明，请先查询原单",
        message_key="trade.error.result_unknown",
    )
    ORDER_STATE_INVALID = ErrorCode(
        code=1_008_002_000,
        description="当前订单状态不允许此操作",
        message_key="trade.error.order_state_invalid",
    )
    PRODUCT_UNAVAILABLE = ErrorCode(
        code=1_008_002_001,
        description="商品已变更或可售库存不足，请重新确认",
        message_key="trade.error.product_unavailable",
    )
    CLAIM_CONFLICT = ErrorCode(
        code=1_008_002_002,
        description="请核对履约领取人及交接记录",
        message_key="trade.error.claim_conflict",
    )
    REFUND_ACTIVE = ErrorCode(
        code=1_008_002_003,
        description="售后处理中，暂时不能履约或确认收货",
        message_key="trade.error.refund_active",
    )
    REFUND_WINDOW_CLOSED = ErrorCode(
        code=1_008_003_000,
        description="已超过自助退款期限，请联系客服",
        message_key="trade.error.refund_window_closed",
    )
    REFUND_STATE_INVALID = ErrorCode(
        code=1_008_003_001,
        description="当前售后状态不允许此操作",
        message_key="trade.error.refund_state_invalid",
    )
    EVIDENCE_REQUIRED = ErrorCode(
        code=1_008_003_002,
        description="请先登记退回验收或撤权凭据",
        message_key="trade.error.evidence_required",
    )
    FACT_MISMATCH = ErrorCode(
        code=1_008_004_000,
        description="交易与支付记录不一致，请核账",
        message_key="trade.error.fact_mismatch",
    )
    REVIEW_REQUIRED = ErrorCode(
        code=1_008_004_001,
        description="资金记录待复核，请先核实原单",
        message_key="trade.error.review_required",
    )
