from typing import Any

from framework.common.schemas import BaseBO
from module_system.dal.dataobject.sms.sms_channel_do import SmsChannelDO
from module_system.dal.dataobject.sms.sms_template_do import SmsTemplateDO


class PreparedSmsDispatchBO(BaseBO):
    template: SmsTemplateDO
    channel: SmsChannelDO
    template_params: dict[str, Any]
    content: str
