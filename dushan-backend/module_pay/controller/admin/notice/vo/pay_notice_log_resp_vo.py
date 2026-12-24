from framework.common.contracts import SnowflakeIdStr
from framework.common.schemas import BaseVO
from framework.starter_database.exception.transaction_outcome import TransactionOutcome
from module_pay.definitions.constants.pay_types import Code, UtcTime, Version


class PayNoticeLogRespVO(BaseVO):
    id: SnowflakeIdStr
    attempt_no: Version
    started_at: UtcTime
    finished_at: UtcTime | None
    outcome: TransactionOutcome | None
    result_code: Code | None
