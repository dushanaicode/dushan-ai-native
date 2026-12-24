from sqlalchemy import select

from framework.starter_database.public import BaseMapper
from framework.starter_di.public import mapper
from module_ai.dal.dataobject.action.ai_action_do import AiActionDO


@mapper()
class AiActionMapper(BaseMapper[AiActionDO]):
    def __init__(self) -> None:
        super().__init__(AiActionDO)

    async def select_owned_for_update(self, identifier: int, user_id: int) -> AiActionDO | None:
        """在调用方写事务内锁定本人记录。"""
        result = await self.execute(
            select(AiActionDO)
            .where(AiActionDO.id == identifier, AiActionDO.user_id == user_id)
            .with_for_update()
            .execution_options(populate_existing=True)
        )
        return result.scalar_one_or_none()
