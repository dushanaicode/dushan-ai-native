from sqlalchemy import select

from framework.starter_database.public import BaseMapper
from framework.starter_di.public import mapper
from module_im.dal.dataobject.im_config_do import ImConfigDO
from module_im.definitions.constants.im_constants import ImConstants


@mapper()
class ImConfigMapper(BaseMapper[ImConfigDO]):
    def __init__(self) -> None:
        super().__init__(ImConfigDO)

    async def get_config(self) -> ImConfigDO | None:
        result = await self.read_from_primary(
            select(ImConfigDO).where(ImConfigDO.id == ImConstants.CONFIG_ID)
        )
        return result.scalar_one_or_none()

    async def lock(self) -> ImConfigDO | None:
        result = await self.execute(
            select(ImConfigDO)
            .where(ImConfigDO.id == ImConstants.CONFIG_ID)
            .with_for_update()
            .execution_options(populate_existing=True)
        )
        return result.scalar_one_or_none()
