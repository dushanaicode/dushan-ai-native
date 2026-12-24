from fastapi import APIRouter, Depends, Query

from framework.common.page import DataPaginator, PageResult
from framework.starter_di.public import (
    DiDependency,
)
from framework.starter_security.public import (
    SecurityRealm,
)
from framework.starter_web.public import (
    Result,
    RoutePolicy,
)
from module_infra.controller.admin.online.vo.online_force_logout_req_vo import (
    OnlineForceLogoutReqVO,
)
from module_infra.controller.admin.online.vo.online_info_req_vo import OnlineInfoReqVO
from module_infra.controller.admin.online.vo.online_info_resp_vo import OnlineInfoRespVO
from module_infra.service.online.online_service import OnlineService

online_controller = APIRouter(prefix="/online", tags=["Infra - 在线用户管理"])


class OnlineController:
    @staticmethod
    @online_controller.get("/list", summary="获取在线用户列表")
    @RoutePolicy(permissions=("infra:online:list",), realm=SecurityRealm.ACCOUNT)
    async def get_monitor_online_list(
        page_req_vo: OnlineInfoReqVO = Query(),
        online_service: OnlineService = Depends(DiDependency(OnlineService)),
        paginator: DataPaginator = Depends(DiDependency(DataPaginator)),
    ) -> Result[PageResult[OnlineInfoRespVO]]:
        online_users = await online_service.get_online_list(page_req_vo)
        return Result.success(paginator.paginate_list(online_users, page_req_vo))

    @staticmethod
    @online_controller.delete("/force-logout", summary="强制退出在线用户")
    @RoutePolicy(permissions=("infra:online:force-logout",), realm=SecurityRealm.ACCOUNT)
    async def delete_monitor_online(
        req_vo: OnlineForceLogoutReqVO = Query(),
        online_service: OnlineService = Depends(DiDependency(OnlineService)),
    ) -> Result[bool]:
        await online_service.force_logout(req_vo.token_id)
        return Result.success(data=True)
