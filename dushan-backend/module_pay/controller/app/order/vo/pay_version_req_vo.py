from module_pay.controller.app.order.vo.pay_id_req_vo import PayIdReqVO
from module_pay.definitions.constants.pay_types import Version


class PayVersionReqVO(PayIdReqVO, validate_by_name=False):
    version: Version
