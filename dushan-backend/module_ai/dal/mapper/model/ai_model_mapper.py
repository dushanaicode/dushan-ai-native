from __future__ import annotations

from sqlalchemy import select

from framework.common.page import PageResult
from framework.starter_database.public import BaseMapper
from framework.starter_di.public import mapper
from module_ai.controller.admin.model.vo.model_page_req_vo import ModelPageReqVO
from module_ai.dal.dataobject.model.ai_model_do import AiModelDO


@mapper()
class AiModelMapper(BaseMapper[AiModelDO]):
    def __init__(self) -> None:
        super().__init__(AiModelDO)

    async def page(self, req: ModelPageReqVO) -> PageResult[AiModelDO]:
        row = AiModelDO
        statement = select(row).order_by(row.id.desc())
        statement = statement.where(row.provider_id == req.provider_id)
        if req.name is not None:
            statement = statement.where(row.name.icontains(req.name, autoescape=True, escape="!"))
        if req.status is not None:
            statement = statement.where(row.status == req.status)
        return await self.paginate_query(statement, req)

    async def find_remote(self, provider_id: int, remote_hash: str) -> AiModelDO | None:
        row = AiModelDO
        result = await self.read_from_primary(
            select(row).where(row.provider_id == provider_id, row.remote_hash == remote_hash)
        )
        return result.scalar_one_or_none()
