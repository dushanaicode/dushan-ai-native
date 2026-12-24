from module_pay.config.credential_settings import CredentialRef
from module_pay.controller.app.order.vo.pay_version_req_vo import PayVersionReqVO


class PayChannelUpdateReqVO(PayVersionReqVO, validate_by_name=False):
    credential_ref: CredentialRef
