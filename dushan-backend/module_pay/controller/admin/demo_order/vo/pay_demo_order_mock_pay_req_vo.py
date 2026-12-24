from framework.common.contracts import SnowflakeIdInput
from module_pay.controller.app.order.vo.pay_version_req_vo import PayVersionReqVO
from module_pay.definitions.constants.pay_types import Version


class PayDemoOrderMockPayReqVO(PayVersionReqVO, validate_by_name=False):
    attempt_id: SnowflakeIdInput
    order_version: Version
