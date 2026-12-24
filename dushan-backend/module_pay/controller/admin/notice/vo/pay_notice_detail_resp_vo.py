from module_pay.controller.admin.notice.vo.pay_notice_log_resp_vo import PayNoticeLogRespVO
from module_pay.controller.admin.notice.vo.pay_notice_resp_vo import PayNoticeRespVO


class PayNoticeDetailRespVO(PayNoticeRespVO):
    logs: list[PayNoticeLogRespVO]
