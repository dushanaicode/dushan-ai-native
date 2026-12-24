from datetime import UTC, datetime
from typing import override

from framework.common.dates import DateUtils
from framework.common.exception import ServiceException
from framework.common.page import PageResult
from framework.starter_database.public import transactional
from framework.starter_di.public import Inject, service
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
from module_crm.dal.dataobject.contact.crm_contact_do import CrmContactDO
from module_crm.dal.dataobject.customer.crm_customer_do import CrmCustomerDO
from module_crm.dal.dataobject.follow_up.crm_follow_up_do import CrmFollowUpDO
from module_crm.dal.mapper.contact.crm_contact_mapper import CrmContactMapper
from module_crm.dal.mapper.customer.crm_customer_mapper import CrmCustomerMapper
from module_crm.dal.mapper.follow_up.crm_follow_up_mapper import CrmFollowUpMapper
from module_crm.definitions.constants.error_code_constants import ErrorCodeConstants
from module_crm.service.customer.crm_customer_service import CrmCustomerService


@service(interface=CrmCustomerService)
class CrmCustomerServiceImpl(CrmCustomerService):
    customers: CrmCustomerMapper = Inject()
    contacts: CrmContactMapper = Inject()
    follow_ups: CrmFollowUpMapper = Inject()
    date_utils: DateUtils = Inject()

    async def _get(self, customer_id: int) -> CrmCustomerDO:
        item = await self.customers.select_by_id(customer_id)
        if item is None:
            raise ServiceException(ErrorCodeConstants.CUSTOMER_NOT_EXISTS)
        return item

    async def _lock(self, customer_id: int, version: int) -> CrmCustomerDO:
        item = await self.customers.lock(customer_id)
        if item is None:
            raise ServiceException(ErrorCodeConstants.CUSTOMER_NOT_EXISTS)
        if item.version != version:
            raise ServiceException(ErrorCodeConstants.VERSION_CONFLICT)
        return item

    async def _advance(self, item: CrmCustomerDO, **changes: object) -> None:
        # 调用方已锁定有效档案，子表修改与版本递增使用同一事务。
        await self.customers.update_by_condition(
            {"version": item.version + 1, **changes}, CrmCustomerDO.id == item.id
        )

    @override
    async def page_customers(self, query: CrmCustomerPageReqVO) -> PageResult[CrmCustomerRespVO]:
        today = self.date_utils.now().date()
        page = await self.customers.select_page(query, today)
        return page.map(lambda row: CrmCustomerRespVO.from_customer(row, today))

    @override
    @transactional
    async def get_customer(self, customer_id: int) -> CrmCustomerDetailRespVO:
        item = await self._get(customer_id)
        contacts = await self.contacts.select_for_customer(customer_id)
        record = CrmCustomerRespVO.from_customer(item, self.date_utils.now().date())
        return CrmCustomerDetailRespVO(**record.model_dump(), contacts=contacts)

    @override
    @transactional
    async def create_customer(self, req: CrmCustomerCreateReqVO) -> int:
        item = CrmCustomerDO(
            **req.to_write_dict(fields={"name", "source"}, exclude_unset=False),
            stage="LEAD",
            version=1,
            converted_at=None,
            next_follow_date=None,
        )
        await self.customers.insert(item)
        return item.id

    @override
    @transactional
    async def update_customer(self, req: CrmCustomerUpdateReqVO) -> None:
        item = await self._lock(req.id, req.version)
        await self._advance(item, **req.to_write_dict(fields={"name", "source"}))

    @override
    @transactional
    async def convert_customer(self, req: CrmCustomerConvertReqVO) -> int:
        item = await self._lock(req.id, req.version)
        if item.stage != "LEAD":
            raise ServiceException(ErrorCodeConstants.ALREADY_CONVERTED)
        await self._advance(
            item, stage="CUSTOMER", converted_at=datetime.now(UTC).replace(tzinfo=None)
        )
        return item.id

    @override
    @transactional
    async def create_contact(self, req: CrmContactCreateReqVO) -> int:
        item = await self._lock(req.customer_id, req.version)
        contact = CrmContactDO(
            **req.to_write_dict(
                fields={"customer_id", "name", "contact_method"}, exclude_unset=False
            )
        )
        await self.contacts.insert(contact)
        await self._advance(item)
        return contact.id

    @override
    @transactional
    async def update_contact(self, req: CrmContactUpdateReqVO) -> None:
        item = await self._lock(req.customer_id, req.version)
        count = await self.contacts.update_by_condition(
            req.to_write_dict(fields={"name", "contact_method"}),
            CrmContactDO.customer_id == item.id,
            CrmContactDO.id == req.id,
        )
        if count != 1:
            raise ServiceException(ErrorCodeConstants.CONTACT_NOT_EXISTS)
        await self._advance(item)

    @override
    async def page_follow_ups(self, query: CrmFollowUpPageReqVO) -> PageResult[CrmFollowUpRespVO]:
        await self._get(query.customer_id)
        page = await self.follow_ups.select_page(query)
        return page.convert(CrmFollowUpRespVO)

    @override
    @transactional
    async def create_follow_up(self, req: CrmFollowUpCreateReqVO) -> int:
        item = await self._lock(req.customer_id, req.version)
        record = CrmFollowUpDO(
            **req.to_write_dict(
                fields={"customer_id", "content", "next_follow_date"}, exclude_unset=False
            )
        )
        await self.follow_ups.insert(record)
        await self._advance(item, next_follow_date=req.next_follow_date)
        return record.id
