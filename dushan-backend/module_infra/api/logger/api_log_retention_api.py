from typing import Protocol, runtime_checkable


@runtime_checkable
class ApiLogRetentionApi(Protocol):
    async def purge_member_logs(self, user_ids: list[int], batch_size: int) -> int:
        """清理明确归属于指定会员的访问和错误日志。"""
        ...
