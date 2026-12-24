from framework.common.contracts import SnowflakeIdInput
from module_ai.controller.admin.chat.vo.conversation_page_req_vo import ConversationPageReqVO


class HistoryQueryReqVO(ConversationPageReqVO):
    conversation_id: SnowflakeIdInput
