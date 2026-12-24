from framework.common.contracts import SnowflakeIdStr
from framework.common.schemas import BaseVO
from module_pay.definitions.constants.pay_types import Code, Count, TradeNumber, UtcTime, Version
from module_pay.definitions.enums.attempt_state_enum import AttemptState
from module_pay.definitions.enums.product_enum import Product


class PayAttemptRespVO(BaseVO):
    id: SnowflakeIdStr
    seq_no: Version
    channel_id: SnowflakeIdStr
    product: Product
    out_trade_no: TradeNumber
    state: AttemptState
    expires_at: UtcTime
    next_check_at: UtcTime | None
    check_count: Count
    last_code: Code | None
    version: Version
    create_time: UtcTime
