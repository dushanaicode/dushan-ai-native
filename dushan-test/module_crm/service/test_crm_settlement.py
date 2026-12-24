from dataclasses import replace
from datetime import date, datetime
from types import SimpleNamespace
from unittest.mock import AsyncMock

import pytest
from pydantic import TypeAdapter, ValidationError

from framework.common.exception import ServiceException
from module_crm.controller.admin.contact.vo.crm_contact_update_req_vo import (
    CrmContactUpdateReqVO,
)
from module_crm.controller.admin.customer.vo.crm_customer_update_req_vo import (
    CrmCustomerUpdateReqVO,
)
from module_crm.controller.admin.receivable.vo.crm_receivable_settle_req_vo import (
    CrmReceivableSettleReqVO,
)
from module_crm.definitions.constants.error_code_constants import ErrorCodeConstants as Errors
from module_crm.service.bpm.contracts import ReceivableSnapshot
from module_crm.service.customer.crm_customer_service_impl import CrmCustomerServiceImpl
from module_crm.service.receivable.crm_settlement_service_impl import CrmSettlementServiceImpl

REQUEST_ID = "1177e498-13df-43e8-8153-21d7254cc15b"
REQUEST = {"id": "501", "ruleVersion": 3, "requestId": REQUEST_ID}
OPEN = ReceivableSnapshot(501, 9, "客户", "x", "尾款", 1250, date(2026, 1, 2), "OPEN", None)


@pytest.mark.parametrize(
    "body",
    [
        {"id": "501", "ruleVersion": 3},
        {"id": "501", "requestId": REQUEST_ID},
        {"id": "501", "requestId": None, "ruleVersion": None},
        {"id": "501", "rule_version": 3, "request_id": REQUEST_ID},
        REQUEST | {"id": 501},
        REQUEST | {"ruleVersion": True},
        REQUEST | {"ruleVersion": 0},
        REQUEST | {"ruleVersion": "3"},
        REQUEST | {"requestId": REQUEST_ID.upper()},
        REQUEST | {"requestId": REQUEST_ID.replace("43e8", "13e8")},
        REQUEST | {"amountFen": 1},
        REQUEST | {"state": "RECEIVED"},
    ],
)
def test_settle_accepts_only_complete_request_shapes(body):
    with pytest.raises(ValidationError):
        TypeAdapter(CrmReceivableSettleReqVO).validate_python(body)


@pytest.fixture
def callback():
    service = CrmSettlementServiceImpl()
    service.customers = AsyncMock()
    service.customers.lock.return_value = SimpleNamespace(name="新名称", stage="CUSTOMER")
    service.receivables = AsyncMock()
    service.receivables.lock.return_value = OPEN
    service.receivables.close_open.return_value = 1
    return service


@pytest.mark.parametrize(
    "change",
    [
        {"customer_id": 8},
        {"entry_no": "other"},
        {"title": "首款"},
        {"amount_fen": 1251},
        {"due_date": date(2026, 1, 3)},
        {"state": "VOID"},
        {"closed_at": datetime(2026, 1, 1)},
    ],
)
async def test_changed_receivable_cannot_be_approved(callback, change):
    callback.receivables.lock.return_value = replace(OPEN, **change)
    with pytest.raises(ServiceException) as error:
        await callback.apply_approved(701, OPEN)
    assert error.value.error_code is Errors.RECEIVABLE_CHANGED
    callback.receivables.close_open.assert_not_awaited()


async def test_only_first_approval_can_set_close_time_even_after_customer_rename(callback):
    closed_at = await callback.apply_approved(701, OPEN)
    callback.receivables.lock.return_value = replace(OPEN, state="RECEIVED", closed_at=closed_at)
    with pytest.raises(ServiceException) as error:
        await callback.apply_approved(701, OPEN)
    assert error.value.error_code is Errors.RECEIVABLE_CHANGED
    callback.receivables.close_open.assert_awaited_once_with(501, "RECEIVED", closed_at)


@pytest.mark.parametrize("count", [0, 2])
async def test_callback_requires_one_update(callback, count):
    callback.receivables.close_open.return_value = count
    with pytest.raises(ServiceException) as error:
        await callback.apply_approved(701, OPEN)
    assert error.value.error_code is Errors.RECEIVABLE_CHANGED


async def test_customer_and_contact_update_keep_required_fields_and_version():
    service = CrmCustomerServiceImpl()
    service.customers = AsyncMock()
    service.contacts = AsyncMock()
    service.contacts.update_by_condition.return_value = 1
    service.customers.lock.return_value = SimpleNamespace(id=9, version=1, source="展会")
    await CrmCustomerServiceImpl.update_customer.__wrapped__(
        service, CrmCustomerUpdateReqVO(id="9", version=1, name="新客户", source=None)
    )
    assert service.customers.update_by_condition.await_args.args[0] == dict(
        version=2, name="新客户", source=None
    )
    service.customers.lock.return_value = SimpleNamespace(id=9, version=2)
    await CrmCustomerServiceImpl.update_contact.__wrapped__(
        service,
        CrmContactUpdateReqVO(
            id="8", customer_id="9", version=2, name="联系人", contact_method="电话"
        ),
    )
    assert service.contacts.update_by_condition.await_args.args[0] == dict(
        name="联系人", contact_method="电话"
    )
    assert service.customers.update_by_condition.await_args.args[0] == {"version": 3}
