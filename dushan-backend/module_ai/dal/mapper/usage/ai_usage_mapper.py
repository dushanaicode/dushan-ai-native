from framework.starter_database.public import BaseMapper
from framework.starter_di.public import mapper
from module_ai.dal.dataobject.usage.ai_usage_do import AiUsageDO


@mapper()
class AiUsageMapper(BaseMapper[AiUsageDO]):
    def __init__(self) -> None:
        super().__init__(AiUsageDO)
