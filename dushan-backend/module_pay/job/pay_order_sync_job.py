from typing import override

from framework.starter_di.public import Inject
from framework.starter_job.public import JobContext, JobHandler, job
from module_pay.job.pay_job_parameters import PayJobParameters
from module_pay.service.pay_order_service import PayOrderService


@job(
    key="pay.order.sync",
    parameters=PayJobParameters,
    source="module_pay",
    capability="pay.order.sync",
)
class PayOrderSyncJob(JobHandler):
    service: PayOrderService = Inject()

    @override
    async def execute(self, parameters: PayJobParameters, context: JobContext) -> str:
        count = await self.service.sweep()
        return f"已检查 {count} 条 / Checked {count} records"
