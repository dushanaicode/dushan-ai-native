from typing import Protocol, runtime_checkable


@runtime_checkable
class MemberRetentionProvider(Protocol):
    """下游模块按会员生命周期封存、清理记录，避免 Member 反向依赖。"""

    async def close_member(self, member_id: int) -> None: ...

    async def purge_member_messages(self, ids: list[int], batch_size: int) -> int: ...
