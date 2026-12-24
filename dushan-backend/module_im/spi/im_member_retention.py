from sqlalchemy import or_

from framework.starter_di.public import Inject, service
from module_im.dal.dataobject.im_message_do import ImMessageDO
from module_im.dal.dataobject.im_service_event_do import ImServiceEventDO
from module_im.dal.dataobject.im_service_session_do import ImServiceSessionDO
from module_im.service.desk.dispatch import ServiceDispatch
from module_member.spi.member.member_retention_provider import MemberRetentionProvider


@service(interface=MemberRetentionProvider)
class ImMemberRetention(MemberRetentionProvider):
    dispatch: ServiceDispatch = Inject()

    async def close_member(self, member_id: int) -> None:
        # 与停用、申请注销、注销完成共用调用方事务。最终资格由会员主键的状态决定。
        config = await self.dispatch.configs.lock()
        row = await self.dispatch.access.sessions.find(
            ImServiceSessionDO.member_id == member_id, lock=True
        )
        if row is not None and row.state != "ended":
            await self.dispatch.close(row, "member_unavailable")
            self.dispatch.schedule(config.assignment_mode)

    async def purge_member_messages(self, ids: list[int], batch_size: int) -> int:
        conversations = await self.dispatch.access.sessions.member_conversations(ids)
        if not conversations:
            return 0
        timeline = self.dispatch.timeline
        await timeline.events.update_by_condition(
            {"from_name": None, "to_name": None},
            ImServiceEventDO.conversation_id.in_(conversations),
            or_(ImServiceEventDO.from_name.is_not(None), ImServiceEventDO.to_name.is_not(None)),
        )
        return await timeline.messages.purge_in_batches_by_condition(
            ImMessageDO.conversation_id.in_(conversations), limit=batch_size
        )
