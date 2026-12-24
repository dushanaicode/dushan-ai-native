from framework.starter_di.public import Inject
from framework.starter_job.public import JobContext, JobHandler, job
from module_member.job.segment.member_segment_calculate_parameters import (
    MemberSegmentCalculateParameters,
)
from module_member.service.segment.member_segment_service import MemberSegmentService


@job(
    key="member.segment.calculate",
    parameters=MemberSegmentCalculateParameters,
    source="module_member",
    capability="member.segment.calculate",
)
class MemberSegmentCalculateJob(JobHandler):
    """在调度工作负载内计算会员动态分群。"""

    segment_service: MemberSegmentService = Inject()

    async def execute(
        self, parameters: MemberSegmentCalculateParameters, context: JobContext
    ) -> str:
        """按参数执行单分群或全部分群的全量/增量计算，失败交给调度器处理。"""
        result = await self.segment_service.calculate_segments(
            segment_id=parameters.segment_id,
            incremental=parameters.incremental,
        )
        return (
            f"会员分群计算完成（mode={result.mode}）："
            f"处理 {result.calculated_segments}/{result.total_segments} 个分群，"
            f"匹配会员 {result.total_matched_users} 人次"
        )
