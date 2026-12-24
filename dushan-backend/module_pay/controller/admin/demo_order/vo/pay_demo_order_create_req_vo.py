from pydantic import Field

from framework.common.contracts import SnowflakeIdInput
from framework.common.schemas import BaseRequestVO
from module_pay.definitions.constants.pay_types import AmountFen, RequestKey, Subject


class PayDemoOrderCreateReqVO(BaseRequestVO, validate_by_name=False):
    request_key: RequestKey
    member_id: SnowflakeIdInput
    title: Subject = Field(description="演示订单标题")
    amount_fen: AmountFen
