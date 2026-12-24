from __future__ import annotations

from sqlalchemy import select

from framework.common.page import PageResult
from framework.starter_database.public import BaseMapper
from framework.starter_di.public import mapper
from module_ai.controller.admin.provider.vo.provider_page_req_vo import ProviderPageReqVO
from module_ai.dal.dataobject.provider.ai_provider_do import AiProviderDO


@mapper()
class AiProviderMapper(BaseMapper[AiProviderDO]):
    def __init__(self) -> None:
        super().__init__(AiProviderDO)

    async def page(self, req: ProviderPageReqVO) -> PageResult[AiProviderDO]:
        row = AiProviderDO
        statement = select(row).order_by(row.id.desc())
        if req.name is not None:
            statement = statement.where(row.name.icontains(req.name, autoescape=True, escape="!"))
        if req.status is not None:
            statement = statement.where(row.status == req.status)
        return await self.paginate_query(statement, req)

    async def find_current(self, identifier: int) -> AiProviderDO | None:
        row = AiProviderDO
        result = await self.read_from_primary(select(row).where(row.id == identifier))
        return result.scalar_one_or_none()
