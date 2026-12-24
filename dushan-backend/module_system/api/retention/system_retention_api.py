from typing import Protocol, runtime_checkable


@runtime_checkable
class SystemRetentionApi(Protocol):
    async def purge_member_records(self, user_ids: list[int], batch_size: int) -> int:
        """清理指定会员的系统记录，保留其他主体及共享引用。"""
        ...
