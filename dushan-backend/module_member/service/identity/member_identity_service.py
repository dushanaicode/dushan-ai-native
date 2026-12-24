from __future__ import annotations

from typing import Any, Protocol, runtime_checkable

from module_member.dal.dataobject.identity.member_identity_do import MemberIdentityDO
from module_member.service.identity.bo.member_identity_bind_bo import MemberIdentityBindBO
from module_member.service.identity.bo.member_identity_query_bo import MemberIdentityQueryBO
from module_member.service.identity.bo.member_identity_unbind_bo import MemberIdentityUnbindBO


@runtime_checkable
class MemberIdentityService(Protocol):
    """会员身份凭证业务接口。"""

    async def get_identity(self, query_bo: MemberIdentityQueryBO) -> MemberIdentityDO | None:
        """按身份类型与唯一标识查询有效凭证。"""
        ...

    async def get_user_id_by_identity(self, query_bo: MemberIdentityQueryBO) -> int | None:
        """按身份凭证反查归属会员编号。"""
        ...

    async def get_identity_list_by_user_id(self, user_id: int) -> list[MemberIdentityDO]:
        """查询指定会员的全部有效身份凭证。"""
        ...

    async def bind_identity(self, bind_bo: MemberIdentityBindBO) -> MemberIdentityDO:
        """为会员绑定身份凭证；同一会员重复绑定保持幂等，跨会员冲突抛异常。"""
        ...

    async def replace_user_identity(
        self,
        user_id: int,
        identity_type: int,
        identifier: str | None,
        *,
        verified: bool = True,
        extra: dict[str, Any] | None = None,
        identifier_prefix: str | None = None,
    ) -> MemberIdentityDO | None:
        """替换会员在指定类型下的旧凭证并绑定新凭证；新标识为 None 时仅软删旧凭证。"""
        ...

    async def unbind_identity(self, unbind_bo: MemberIdentityUnbindBO) -> None:
        """校验归属后软删除指定身份凭证。"""
        ...
