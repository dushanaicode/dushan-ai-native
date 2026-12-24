from sqlalchemy import select

from framework.starter_database.public import BaseMapper
from framework.starter_di.public import mapper
from module_im.dal.dataobject.im_reception_do import ImReceptionDO


@mapper()
class ImReceptionMapper(BaseMapper[ImReceptionDO]):
    def __init__(self) -> None:
        super().__init__(ImReceptionDO)

    async def lock(self, segment: int) -> ImReceptionDO | None:
        stmt = (
            select(ImReceptionDO)
            .where(ImReceptionDO.id == segment)
            .with_for_update()
            .execution_options(populate_existing=True)
        )
        return (await self.execute(stmt)).scalar_one_or_none()
