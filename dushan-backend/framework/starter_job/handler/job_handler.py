from abc import ABC, abstractmethod

from framework.starter_job.core.job_settlement import classify_job_error_state


class JobHandler(ABC):
    """每次尝试从 DI 解析新实例；同步 execute 在受管线程中完成。"""

    @abstractmethod
    def execute(self, parameters, context): ...

    async def pre_execute(self, context):
        return True

    async def post_execute(self, result, context):
        """可选业务收尾；此时 execute 已完成，抛错按结果未知处理，不自动重排。"""

    async def on_error(self, error, context):
        """按事务结果返回终态：缺失、已提交、未知或矛盾结果转 UNKNOWN，否则返回 FAILED。"""
        return classify_job_error_state(error)
