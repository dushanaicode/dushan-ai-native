from typing import Any

from framework.common.schemas import BaseBO
from module_system.dal.dataobject.mail.mail_account_do import MailAccountDO
from module_system.dal.dataobject.mail.mail_template_do import MailTemplateDO


class PreparedMailDispatchBO(BaseBO):
    template: MailTemplateDO
    account: MailAccountDO
    template_params: dict[str, Any]
    title: str
    content: str
