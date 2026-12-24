from typing import Protocol, runtime_checkable

from framework.common.page import PageResult
from module_crm.controller.admin.contact.vo.crm_contact_create_req_vo import CrmContactCreateReqVO
from module_crm.controller.admin.contact.vo.crm_contact_update_req_vo import CrmContactUpdateReqVO
from module_crm.controller.admin.customer.vo.crm_customer_convert_req_vo import (
    CrmCustomerConvertReqVO,
)
from module_crm.controller.admin.customer.vo.crm_customer_create_req_vo import (
    CrmCustomerCreateReqVO,
)
from module_crm.controller.admin.customer.vo.crm_customer_detail_resp_vo import (
    CrmCustomerDetailRespVO,
)
from module_crm.controller.admin.customer.vo.crm_customer_page_req_vo import CrmCustomerPageReqVO
from module_crm.controller.admin.customer.vo.crm_customer_resp_vo import CrmCustomerRespVO
from module_crm.controller.admin.customer.vo.crm_customer_update_req_vo import (
    CrmCustomerUpdateReqVO,
)
from module_crm.controller.admin.follow_up.vo.crm_follow_up_create_req_vo import (
    CrmFollowUpCreateReqVO,
)
from module_crm.controller.admin.follow_up.vo.crm_follow_up_page_req_vo import CrmFollowUpPageReqVO
from module_crm.controller.admin.follow_up.vo.crm_follow_up_resp_vo import CrmFollowUpRespVO


@runtime_checkable
class CrmCustomerService(Protocol):
    async def page_customers(
        self, query: CrmCustomerPageReqVO
    ) -> PageResult[CrmCustomerRespVO]: ...

    async def get_customer(self, customer_id: int) -> CrmCustomerDetailRespVO: ...

    async def create_customer(self, req: CrmCustomerCreateReqVO) -> int: ...

    async def update_customer(self, req: CrmCustomerUpdateReqVO) -> None: ...

    async def convert_customer(self, req: CrmCustomerConvertReqVO) -> int: ...

    async def create_contact(self, req: CrmContactCreateReqVO) -> int: ...

    async def update_contact(self, req: CrmContactUpdateReqVO) -> None: ...

    async def page_follow_ups(
        self, query: CrmFollowUpPageReqVO
    ) -> PageResult[CrmFollowUpRespVO]: ...

    async def create_follow_up(self, req: CrmFollowUpCreateReqVO) -> int: ...
