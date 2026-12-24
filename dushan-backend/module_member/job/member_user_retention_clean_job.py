from typing import override

from pydantic import Field

from framework.common.schemas import BaseBO
from framework.starter_di.public import Inject
from framework.starter_job.public import JobContext, JobHandler, job
from module_member.service.user.member_user_service import MemberUserService


class MemberUserRetentionCleanParameters(BaseBO):
    batch_size: int = Field(default=100, ge=1, le=1000, description="每批会员或记录数上限")


@job(
    key="member.user.retention.clean",
    parameters=MemberUserRetentionCleanParameters,
    source="module_member",
    capability="member.user.retention.clean",
)
class MemberUserRetentionCleanJob(JobHandler):
    """每日清理已注销会员超过保留期的个人记录。"""

    member_user_service: MemberUserService = Inject()

    @override
    async def execute(
        self, parameters: MemberUserRetentionCleanParameters, context: JobContext
    ) -> str:
        count = await self.member_user_service.clean_retained_records(
            context.scheduled_at, parameters.batch_size
        )
        return f"清理注销会员记录 {count} 条"
