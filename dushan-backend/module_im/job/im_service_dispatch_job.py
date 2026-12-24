from typing import override

from framework.common.schemas import BaseBO
from framework.starter_di.public import Inject
from framework.starter_job.public import JobContext, JobHandler, job
from module_im.service.desk.dispatch import ServiceDispatch


class DispatchParameters(BaseBO):
    """只接受空参数。"""


@job(
    key="im.service.dispatch",
    parameters=DispatchParameters,
    source="module_im",
    capability="im.service.dispatch",
)
class ImServiceDispatchJob(JobHandler):
    dispatch: ServiceDispatch = Inject()

    @override
    async def execute(self, parameters: DispatchParameters, context: JobContext) -> str:
        count = await self.dispatch.sweep()
        return f"已回收 {count} 个客服会话 / Released {count} service sessions"
