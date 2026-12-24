from fastapi import APIRouter, Body, Depends, Query

from framework.starter_di.public import DiDependency
from framework.starter_security.public import SecurityContext, SecurityRealm
from framework.starter_web.public import Result, RoutePolicy
from module_member.controller.app.social.vo.app_social_user_bind_req_vo import (
    AppSocialUserBindReqVO,
)
from module_member.controller.app.social.vo.app_social_user_get_req_vo import (
    AppSocialUserGetReqVO,
)
from module_member.controller.app.social.vo.app_social_user_resp_vo import AppSocialUserRespVO
from module_member.controller.app.social.vo.app_social_user_unbind_req_vo import (
    AppSocialUserUnbindReqVO,
)
from module_member.service.social.member_social_user_service import MemberSocialUserService

app_social_user_controller = APIRouter(prefix="/social-user", tags=["用户 App - 社交用户"])


class AppSocialUserController:
    """用户 App 端浏览器社交账号绑定与解绑控制器。"""

    @staticmethod
    @app_social_user_controller.post("/bind", summary="社交绑定，使用 code 授权码")
    @RoutePolicy(domain="member", realm=SecurityRealm.ACCOUNT)
    async def social_bind(
        req_vo: AppSocialUserBindReqVO,
        social_user_service: MemberSocialUserService = Depends(
            DiDependency(MemberSocialUserService)
        ),
        security: SecurityContext = Depends(DiDependency(SecurityContext)),
    ) -> Result[str]:
        """绑定浏览器社交账号至当前会员并同步维护身份凭证。"""
        openid = await social_user_service.bind_social_user(
            int(security.require().account_id), req_vo
        )
        return Result.success(data=openid)

    @staticmethod
    @app_social_user_controller.delete("/unbind", summary="取消社交绑定")
    @RoutePolicy(domain="member", realm=SecurityRealm.ACCOUNT)
    async def social_unbind(
        req_vo: AppSocialUserUnbindReqVO = Body(...),
        social_user_service: MemberSocialUserService = Depends(
            DiDependency(MemberSocialUserService)
        ),
        security: SecurityContext = Depends(DiDependency(SecurityContext)),
    ) -> Result[bool]:
        """解绑当前会员的指定社交账号并同步软删身份凭证。"""
        await social_user_service.unbind_social_user(int(security.require().account_id), req_vo)
        return Result.success(data=True)

    @staticmethod
    @app_social_user_controller.get("/get", summary="获得当前会员社交绑定信息")
    @RoutePolicy(domain="member", realm=SecurityRealm.ACCOUNT)
    async def get_social_user(
        req_vo: AppSocialUserGetReqVO = Query(),
        social_user_service: MemberSocialUserService = Depends(
            DiDependency(MemberSocialUserService)
        ),
        security: SecurityContext = Depends(DiDependency(SecurityContext)),
    ) -> Result[AppSocialUserRespVO | None]:
        """查询当前会员在指定平台的社交绑定信息，未绑定返回 data=None。"""
        social_user = await social_user_service.get_social_user(
            int(security.require().account_id), req_vo.type
        )
        if social_user is None:
            return Result.success(data=None)
        return Result.success(data=AppSocialUserRespVO.model_validate(social_user))
