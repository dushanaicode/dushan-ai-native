from sqlalchemy import select

from framework.starter_database.public import BaseMapper
from framework.starter_di.public import mapper
from module_ai.dal.dataobject.tool.ai_tool_policy_do import AiToolPolicyDO


@mapper()
class AiToolPolicyMapper(BaseMapper[AiToolPolicyDO]):
    def __init__(self) -> None:
        super().__init__(AiToolPolicyDO)

    async def select_admin(self) -> AiToolPolicyDO:
        """只接受初始化的唯一策略，缺失时禁止推断为空授权。"""
        result = await self.read_from_primary(
            select(AiToolPolicyDO).where(AiToolPolicyDO.scope_code == "admin")
        )
        return result.scalar_one()
