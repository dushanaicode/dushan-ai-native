from typing import override

from framework.starter_di.public import Inject
from framework.starter_job.public import JobContext, JobHandler, job
from module_member.job.point.member_point_expire_parameters import MemberPointExpireParameters
from module_member.service.point.member_point_account_service import MemberPointAccountService


@job(
    key="member.point.expire",
    parameters=MemberPointExpireParameters,
    source="module_member",
    capability="member.point.expire",
)
class MemberPointExpireJob(JobHandler):
    """在调度工作负载内清理已到期的会员积分批次。"""

    member_point_account_service: MemberPointAccountService = Inject()

    @override
    async def execute(self, parameters: MemberPointExpireParameters, context: JobContext) -> str:
        """按本次计划时刻与单批上限执行积分过期清理，失败交给调度器处理。"""
        users_count, points_count = await self.member_point_account_service.expire_point_records(
            now=context.scheduled_at, batch_size=parameters.batch_size
        )
        return f"清理 {users_count} 个会员的过期积分，共 {points_count} 积分"
