from fastapi import APIRouter

from module_crm.controller.admin.contact.crm_contact_controller import crm_contact_controller
from module_crm.controller.admin.customer.crm_customer_controller import crm_customer_controller
from module_crm.controller.admin.follow_up.crm_follow_up_controller import crm_follow_up_controller
from module_crm.controller.admin.receivable.crm_receivable_controller import (
    crm_receivable_controller,
)

admin_router = APIRouter()
admin_router.include_router(crm_customer_controller)
admin_router.include_router(crm_contact_controller)
admin_router.include_router(crm_follow_up_controller)
admin_router.include_router(crm_receivable_controller)
