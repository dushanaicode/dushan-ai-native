from framework.common.contracts import SnowflakeIdStr
from module_pay.controller.admin.refund.vo.pay_refund_summary_resp_vo import PayRefundSummaryRespVO
from module_pay.definitions.constants.pay_types import Code, Count, Number, ShortNumber, UtcTime
from module_pay.definitions.enums.refund_reason_enum import RefundReason


class PayRefundDetailRespVO(PayRefundSummaryRespVO):
    app_id: SnowflakeIdStr
    member_id: SnowflakeIdStr
    receipt_id: SnowflakeIdStr
    out_refund_no: ShortNumber
    reason_code: RefundReason
    channel_refund_no: Number | None
    next_check_at: UtcTime | None
    check_count: Count
    last_code: Code | None
    create_time: UtcTime
