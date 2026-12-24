from framework.common.contracts import SnowflakeIdInput
from module_pay.controller.app.order.vo.pay_version_req_vo import PayVersionReqVO


class MockPayReqVO(PayVersionReqVO, validate_by_name=False):
    attempt_id: SnowflakeIdInput
