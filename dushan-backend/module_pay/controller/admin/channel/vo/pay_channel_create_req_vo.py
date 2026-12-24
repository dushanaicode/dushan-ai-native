from framework.common.contracts import SnowflakeIdInput
from framework.common.schemas import BaseRequestVO
from module_pay.config.credential_settings import CredentialRef
from module_pay.definitions.enums.product_enum import Product


class PayChannelCreateReqVO(BaseRequestVO, validate_by_name=False):
    app_id: SnowflakeIdInput
    product: Product
    credential_ref: CredentialRef
