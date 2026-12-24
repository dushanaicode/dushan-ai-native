from sqlalchemy import UniqueConstraint

from framework.starter_data_permission.core.data_permission_registry import DataPermissionRegistry
from framework.starter_database.public import BaseDO
from module_crm.dal.dataobject.contact.crm_contact_do import CrmContactDO
from module_crm.dal.dataobject.customer.crm_customer_do import CrmCustomerDO
from module_crm.dal.dataobject.follow_up.crm_follow_up_do import CrmFollowUpDO
from module_crm.dal.dataobject.receivable.crm_receivable_do import CrmReceivableDO


def test_crm_schema():
    models = [CrmCustomerDO, CrmContactDO, CrmFollowUpDO, CrmReceivableDO]
    registry = DataPermissionRegistry(models)
    expected = {
        "crm_customer": {("stage", "id"), ("next_follow_date", "id")},
        "crm_contact": {("customer_id", "id")},
        "crm_follow_up": {("customer_id", "create_time", "id")},
        "crm_receivable": {("customer_id", "id"), ("state", "due_date", "id")},
    }
    for model in models:
        assert issubclass(model, BaseDO)
        table = model.__table__
        assert registry.require(table).public
        assert table.comment and all(col.comment for col in table.columns)
        assert {tuple(i.columns.keys()) for i in table.indexes} == expected.pop(table.name)
        assert all(i.name.startswith("ix_") for i in table.indexes)
        assert [
            (fk.parent.name, fk.target_fullname, fk.onupdate, fk.ondelete)
            for fk in table.foreign_keys
        ] == ([] if model is CrmCustomerDO else [("customer_id", "crm_customer.id", None, None)])
        assert all(fk.name.startswith("fk_") for fk in table.foreign_key_constraints)
        assert [
            tuple(c.columns.keys()) for c in table.constraints if isinstance(c, UniqueConstraint)
        ] == ([("entry_no",)] if model is CrmReceivableDO else [])
    assert not expected
