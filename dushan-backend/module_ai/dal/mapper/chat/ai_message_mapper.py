from framework.starter_database.public import BaseMapper
from framework.starter_di.public import mapper
from module_ai.dal.dataobject.chat.ai_message_do import AiMessageDO


@mapper()
class AiMessageMapper(BaseMapper[AiMessageDO]):
    def __init__(self) -> None:
        super().__init__(AiMessageDO)
