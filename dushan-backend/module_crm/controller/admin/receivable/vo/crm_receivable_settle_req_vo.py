from pydantic import ConfigDict, Field

from framework.common.schemas.request import IdReqVO


class CrmReceivableSubmitReqVO(IdReqVO):
    model_config = ConfigDict(validate_by_name=False)

    rule_version: int = Field(strict=True, ge=1, le=2_147_483_647)
    request_id: str = Field(
        pattern=r"^[0-9a-f]{8}-[0-9a-f]{4}-4[0-9a-f]{3}-[89ab][0-9a-f]{3}-[0-9a-f]{12}$"
    )


CrmReceivableSettleReqVO = IdReqVO | CrmReceivableSubmitReqVO
