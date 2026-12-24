from framework.common.schemas import BaseVO
from framework.starter_ai.public import Count


class UsageSummaryRespVO(BaseVO):
    calls: Count
    failed: Count
    actual_calls: Count
    estimated_calls: Count
    unknown_calls: Count
    actual_input: Count
    actual_output: Count
    estimated_input: Count
    estimated_output: Count
