from framework.common.schemas import BaseBO


class NoticeLogResultBO(BaseBO):
    notice_log_id: int
    success_count: int
    fail_count: int
    delivered_count: int
    partial_fail_count: int = 0
    skipped_count: int = 0
    partial_skipped_count: int = 0
    unknown_count: int = 0
    final_delivered_count: int = 0
