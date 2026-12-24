from typing import override

from framework.common.schemas import BaseBO
from framework.starter_di.public import Inject
from framework.starter_job.public import JobContext, JobHandler, job
from module_member.service.user.member_user_service import MemberUserService


class MemberUserDeleteParameters(BaseBO):
    """会员注销任务只接受空参数。"""


@job(
    key="member.user.delete",
    parameters=MemberUserDeleteParameters,
    source="module_member",
    capability="member.user.delete",
)
class MemberUserDeleteJob(JobHandler):
    """每日执行已过冷静期的会员注销。"""

    member_user_service: MemberUserService = Inject()

    @override
    async def execute(self, parameters: MemberUserDeleteParameters, context: JobContext) -> str:
        completed, failed = await self.member_user_service.delete_due_users(context.scheduled_at)
        return f"注销会员 {completed} 人，失败 {failed} 人"
