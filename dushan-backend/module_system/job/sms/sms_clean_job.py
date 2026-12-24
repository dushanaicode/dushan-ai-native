from datetime import timedelta, timezone
from typing import override

from pydantic import Field

from framework.common.schemas import BaseBO
from framework.starter_di.public import Inject
from framework.starter_job.public import JobContext, JobHandler, job
from module_system.service.sms.sms_code_service import SmsCodeService


class SmsCleanParameters(BaseBO):
    retain_days: int = Field(default=180, ge=1, description="短信记录保留天数")
    batch_size: int = Field(default=100, ge=1, le=1000, description="单批清理记录数上限")


@job(
    key="system.sms.clean",
    parameters=SmsCleanParameters,
    source="module_system",
    capability="system.sms.clean",
)
class SmsCleanJob(JobHandler):
    """每日按创建时间清理短信验证码和发送日志。"""

    sms_code_service: SmsCodeService = Inject()

    @override
    async def execute(self, parameters: SmsCleanParameters, context: JobContext) -> str:
        now = context.scheduled_at.astimezone(timezone.utc).replace(tzinfo=None)
        if parameters.retain_days >= now.toordinal():
            return "清理短信记录 0 条"
        count = await self.sms_code_service.clean_sms_records(
            now - timedelta(days=parameters.retain_days), parameters.batch_size
        )
        return f"清理短信记录 {count} 条"
