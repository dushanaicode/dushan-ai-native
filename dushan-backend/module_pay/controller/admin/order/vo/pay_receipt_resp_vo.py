from framework.common.contracts import SnowflakeIdStr
from framework.common.schemas import BaseVO
from module_pay.definitions.constants.pay_types import AmountFen, Code, Currency, Number, UtcTime
from module_pay.definitions.enums.provider_enum import Provider
from module_pay.definitions.enums.receipt_disposition_enum import ReceiptDisposition


class PayReceiptRespVO(BaseVO):
    id: SnowflakeIdStr
    attempt_id: SnowflakeIdStr
    provider: Provider
    trade_no: Number
    amount_fen: AmountFen
    currency: Currency
    paid_at: UtcTime
    disposition: ReceiptDisposition
    reason_code: Code | None
