from framework.starter_di.public import (
    Inject,
    service,
)
from module_system.service.dept.dept_service import DeptService


@service
class DeptParseFunction:
    NAME = "get_dept_by_id"
    delegate: DeptService = Inject()

    async def apply(self, value):
        if value is None:
            return ""
        dept_id = int(value)
        item = await self.delegate.get_dept(dept_id)
        return f"未知部门({dept_id})" if item is None else item.name
