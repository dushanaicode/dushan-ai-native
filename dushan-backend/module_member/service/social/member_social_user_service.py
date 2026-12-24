from __future__ import annotations

from typing import Protocol, runtime_checkable

from module_member.controller.app.social.vo.app_social_user_bind_req_vo import (
    AppSocialUserBindReqVO,
)
from module_member.controller.app.social.vo.app_social_user_unbind_req_vo import (
    AppSocialUserUnbindReqVO,
)
from module_system.api.social.dto.social_user_resp_dto import SocialUserRespDTO


@runtime_checkable
class MemberSocialUserService(Protocol):
    """App 端会员浏览器社交账号绑定与解绑业务接口。"""

    async def bind_social_user(self, user_id: int, req_vo: AppSocialUserBindReqVO) -> str:
        """为会员绑定社交账号并同步维护 member_identity，返回 openid。"""
        ...

    async def unbind_social_user(self, user_id: int, req_vo: AppSocialUserUnbindReqVO) -> None:
        """为会员解绑社交账号并同步软删对应 member_identity。"""
        ...

    async def get_social_user(self, user_id: int, social_type: int) -> SocialUserRespDTO | None:
        """查询会员在指定社交平台的绑定信息，未绑定返回 None。"""
        ...
