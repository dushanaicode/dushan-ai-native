from typing import Protocol, runtime_checkable

from module_pay.controller.app.order.vo.pay_version_req_vo import PayVersionReqVO
from module_pay.dal.dataobject.pay_notice_do import PayNoticeDO


@runtime_checkable
class PayNoticeService(Protocol):
    async def retry(self, req: PayVersionReqVO) -> None: ...

    async def dispatch(self, mapping: PayNoticeDO) -> None: ...

    async def sweep(self) -> int: ...
