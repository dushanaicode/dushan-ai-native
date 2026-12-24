from module_crm.controller.admin.contact.vo.crm_contact_resp_vo import CrmContactRespVO
from module_crm.controller.admin.customer.vo.crm_customer_resp_vo import CrmCustomerRespVO


class CrmCustomerDetailRespVO(CrmCustomerRespVO):
    contacts: list[CrmContactRespVO]
