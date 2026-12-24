from framework.common.contracts import SnowflakeIdInput
from framework.common.page import PageQuery


class CrmFollowUpPageReqVO(PageQuery):
    customer_id: SnowflakeIdInput
