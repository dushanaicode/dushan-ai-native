from typing import override

from framework.common.schemas import BaseBO
from framework.starter_di.public import Inject
from framework.starter_job.public import JobContext, JobHandler, job
from module_trade.definitions.constants.trade_job_constants import ORDER_RECEIVE, ORDER_RECONCILE
from module_trade.service.trade_command_service import TradeCommandService


class TradeJobParameters(BaseBO):
    """作业无业务参数，自动收货按当前配置判断。"""


def _result(count: int, failures: list[int]) -> str:
    summary = f"已检查 {count} 条 / Checked {count} records"
    if not failures:
        return summary
    codes = ", ".join(str(code) for code in sorted(set(failures)))
    return f"{summary}, 失败 {len(failures)} 条 / Failed {len(failures)} records [{codes}]"


@job(
    key=ORDER_RECONCILE,
    parameters=TradeJobParameters,
    source="module_trade",
    capability=ORDER_RECONCILE,
)
class TradeOrderReconcileJob(JobHandler):
    service: TradeCommandService = Inject()

    @override
    async def execute(self, parameters: TradeJobParameters, context: JobContext) -> str:
        return _result(*await self.service.sweep(ORDER_RECONCILE))


@job(
    key=ORDER_RECEIVE,
    parameters=TradeJobParameters,
    source="module_trade",
    capability=ORDER_RECEIVE,
)
class TradeOrderReceiveJob(JobHandler):
    service: TradeCommandService = Inject()

    @override
    async def execute(self, parameters: TradeJobParameters, context: JobContext) -> str:
        return _result(*await self.service.sweep(ORDER_RECEIVE))
