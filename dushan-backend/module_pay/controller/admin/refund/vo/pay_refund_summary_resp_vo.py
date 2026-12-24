from module_pay.controller.app.refund.vo.pay_refund_resp_vo import PayRefundRespVO
from module_pay.definitions.constants.pay_types import RequestKey, Version


class PayRefundSummaryRespVO(PayRefundRespVO):
    app_name: str
    member_nickname: str | None
    biz_refund_no: RequestKey
    version: Version
