from fastapi import APIRouter, Depends, Query

from framework.common.page import PageResult
from framework.starter_di.public import DiDependency
from framework.starter_security.public import SecurityRealm
from framework.starter_web.public import Result, RoutePolicy
from module_ai.controller.admin.usage.vo.usage_filter_req_vo import UsageFilterReqVO
from module_ai.controller.admin.usage.vo.usage_query_req_vo import UsageQueryReqVO
from module_ai.controller.admin.usage.vo.usage_resp_vo import UsageRespVO
from module_ai.controller.admin.usage.vo.usage_summary_resp_vo import UsageSummaryRespVO
from module_ai.framework.chat.error_text import ErrorText
from module_ai.service.usage.usage_service import UsageService
from module_system.api.user.admin_user_api import AdminUserApi

usage_router = APIRouter(prefix="/usage", tags=["AI 助手 - 用量"])


class UsageController:
    @staticmethod
    @usage_router.get("/page", summary="分页查询调用明细")
    @RoutePolicy(
        realm=SecurityRealm.ACCOUNT,
        domain="admin",
        permissions=("ai:usage:query",),
        permission_mode="all",
    )
    async def page(
        req: UsageQueryReqVO = Query(),
        service: UsageService = Depends(DiDependency(UsageService)),
        users: AdminUserApi = Depends(DiDependency(AdminUserApi)),
        errors: ErrorText = Depends(DiDependency(ErrorText)),
    ) -> Result[PageResult[UsageRespVO]]:
        page = await service.page(req)
        if not page.items:
            return Result.success(data=PageResult[UsageRespVO].empty(page.total))
        # 员工删除或超出当前数据范围后，计量记录仍须可查。
        employees = await users.get_user_map({int(row.user_id) for row in page.items})
        names = {key: user.nickname for key, user in employees.items()}
        models = await service.model_names({int(row.model_id) for row in page.items})
        return Result.success(
            data=PageResult[UsageRespVO](
                items=[
                    UsageRespVO(
                        **row.model_dump(),
                        error_text=errors.resolve(row.error_code),
                        user_name=names.get(int(row.user_id)),
                        model_name=models[int(row.model_id)],
                    )
                    for row in page.items
                ],
                total=page.total,
            )
        )

    @staticmethod
    @usage_router.get("/summary", summary="汇总调用用量")
    @RoutePolicy(
        realm=SecurityRealm.ACCOUNT,
        domain="admin",
        permissions=("ai:usage:query",),
        permission_mode="all",
    )
    async def summary(
        req: UsageFilterReqVO = Query(),
        service: UsageService = Depends(DiDependency(UsageService)),
    ) -> Result[UsageSummaryRespVO]:
        return Result.success(data=await service.summary(req))
