from __future__ import annotations

from typing import Protocol, runtime_checkable

from module_system.spi.member.dto.member_auth_subject_dto import MemberAuthSubjectDTO


@runtime_checkable
class MemberAuthSubjectProvider(Protocol):
    """由会员模块实现，向系统认证链提供会员主体与凭据版本投影。"""

    async def get_subject(self, user_id: int) -> MemberAuthSubjectDTO | None:
        """按会员编号查询主库会员认证主体，不存在时返回 None。"""
        ...
