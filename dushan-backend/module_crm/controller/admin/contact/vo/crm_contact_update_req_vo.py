from framework.common.contracts import SnowflakeIdInput
from module_crm.controller.admin.contact.vo.crm_contact_create_req_vo import CrmContactCreateReqVO


class CrmContactUpdateReqVO(CrmContactCreateReqVO):
    id: SnowflakeIdInput
