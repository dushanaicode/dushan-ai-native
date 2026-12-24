from fastapi import APIRouter, Depends, Query, Response

from framework.common.page import PageResult
from framework.starter_di.public import DiDependency
from framework.starter_security.public import SecurityRealm
from framework.starter_web.public import AccessLogPolicy, Result, RoutePolicy
from module_crm.controller.admin.bpm.vo.bpm_vo import (
    ActionRespVO,
    ApprovalPageReqVO,
    ApproveReqVO,
    CcRespVO,
    DetailRespVO,
    DonePageReqVO,
    InstanceReqVO,
    MinePageReqVO,
    MineRespVO,
    RejectReqVO,
    RuleQueryVO,
    RuleVO,
    TaskRespVO,
    TerminateReqVO,
)
from module_crm.service.bpm.bpm_access_service import (
    COPY,
    DONE,
    HANDLE,
    LEDGER,
    MINE,
    RULE,
    TERMINATE,
    TODO,
    UPDATE,
    WITHDRAW,
)
from module_crm.service.bpm.bpm_action_service import BpmActionService
from module_crm.service.bpm.bpm_query_service import BpmQueryService
from module_crm.service.bpm.bpm_rule_service import BpmRuleService

bpm_router = APIRouter(prefix="/admin-api/bpm", tags=["标收审批"])


class BpmController:
    @staticmethod
    @bpm_router.get("/rule/get", summary="查看审批设置")
    @RoutePolicy(
        realm=SecurityRealm.ACCOUNT, domain="admin", permission_mode="all", permissions=RULE
    )
    @AccessLogPolicy(enabled=False)
    async def rule_get(
        response: Response,
        req: RuleQueryVO = Query(),
        service: BpmRuleService = Depends(DiDependency(BpmRuleService)),
    ) -> Result[RuleVO]:
        response.headers["Cache-Control"] = "no-store"
        return Result.success(data=await service.get())

    @staticmethod
    @bpm_router.put("/rule/update", summary="保存审批设置")
    @RoutePolicy(
        realm=SecurityRealm.ACCOUNT, domain="admin", permission_mode="all", permissions=UPDATE
    )
    @AccessLogPolicy(enabled=False)
    async def rule_update(
        response: Response,
        req: RuleVO,
        service: BpmRuleService = Depends(DiDependency(BpmRuleService)),
    ) -> Result[RuleVO]:
        response.headers["Cache-Control"] = "no-store"
        return Result.success(data=await service.update(req))

    @staticmethod
    @bpm_router.get("/task/todo-page", summary="查询我的待办")
    @RoutePolicy(
        realm=SecurityRealm.ACCOUNT, domain="admin", permission_mode="all", permissions=TODO
    )
    @AccessLogPolicy(enabled=False)
    async def task_todo_page(
        response: Response,
        req: ApprovalPageReqVO = Query(),
        service: BpmQueryService = Depends(DiDependency(BpmQueryService)),
    ) -> Result[PageResult[TaskRespVO]]:
        response.headers["Cache-Control"] = "no-store"
        return Result.success(data=await service.task_page(req))

    @staticmethod
    @bpm_router.get("/task/done-page", summary="查询我的已办")
    @RoutePolicy(
        realm=SecurityRealm.ACCOUNT, domain="admin", permission_mode="all", permissions=DONE
    )
    @AccessLogPolicy(enabled=False)
    async def task_done_page(
        response: Response,
        req: DonePageReqVO = Query(),
        service: BpmQueryService = Depends(DiDependency(BpmQueryService)),
    ) -> Result[PageResult[TaskRespVO]]:
        response.headers["Cache-Control"] = "no-store"
        return Result.success(data=await service.task_page(req))

    @staticmethod
    @bpm_router.get("/instance/my-page", summary="查询我发起的申请")
    @RoutePolicy(
        realm=SecurityRealm.ACCOUNT, domain="admin", permission_mode="all", permissions=MINE
    )
    @AccessLogPolicy(enabled=False)
    async def instance_my_page(
        response: Response,
        req: MinePageReqVO = Query(),
        service: BpmQueryService = Depends(DiDependency(BpmQueryService)),
    ) -> Result[PageResult[MineRespVO]]:
        response.headers["Cache-Control"] = "no-store"
        return Result.success(data=await service.mine(req))

    @staticmethod
    @bpm_router.get("/cc/my-page", summary="查询抄送我的结果")
    @RoutePolicy(
        realm=SecurityRealm.ACCOUNT, domain="admin", permission_mode="all", permissions=COPY
    )
    @AccessLogPolicy(enabled=False)
    async def cc_my_page(
        response: Response,
        req: ApprovalPageReqVO = Query(),
        service: BpmQueryService = Depends(DiDependency(BpmQueryService)),
    ) -> Result[PageResult[CcRespVO]]:
        response.headers["Cache-Control"] = "no-store"
        return Result.success(data=await service.cc(req))

    @staticmethod
    @bpm_router.get("/instance/get", summary="查看审批详情")
    @RoutePolicy(
        realm=SecurityRealm.ACCOUNT, domain="admin", permission_mode="all", permissions=LEDGER
    )
    @AccessLogPolicy(enabled=False)
    async def instance_get(
        response: Response,
        req: InstanceReqVO = Query(),
        service: BpmQueryService = Depends(DiDependency(BpmQueryService)),
    ) -> Result[DetailRespVO]:
        response.headers["Cache-Control"] = "no-store"
        return Result.success(data=await service.detail(req.instance_id))

    @staticmethod
    @bpm_router.put("/task/approve", summary="同意申请")
    @RoutePolicy(
        realm=SecurityRealm.ACCOUNT, domain="admin", permission_mode="all", permissions=HANDLE
    )
    @AccessLogPolicy(enabled=False)
    async def task_approve(
        response: Response,
        req: ApproveReqVO,
        service: BpmActionService = Depends(DiDependency(BpmActionService)),
    ) -> Result[ActionRespVO]:
        response.headers["Cache-Control"] = "no-store"
        return Result.success(data=await service.handle(req))

    @staticmethod
    @bpm_router.put("/task/reject", summary="驳回申请")
    @RoutePolicy(
        realm=SecurityRealm.ACCOUNT, domain="admin", permission_mode="all", permissions=HANDLE
    )
    @AccessLogPolicy(enabled=False)
    async def task_reject(
        response: Response,
        req: RejectReqVO,
        service: BpmActionService = Depends(DiDependency(BpmActionService)),
    ) -> Result[ActionRespVO]:
        response.headers["Cache-Control"] = "no-store"
        return Result.success(data=await service.handle(req))

    @staticmethod
    @bpm_router.put("/instance/withdraw", summary="撤回申请")
    @RoutePolicy(
        realm=SecurityRealm.ACCOUNT, domain="admin", permission_mode="all", permissions=WITHDRAW
    )
    @AccessLogPolicy(enabled=False)
    async def instance_withdraw(
        response: Response,
        req: InstanceReqVO,
        service: BpmActionService = Depends(DiDependency(BpmActionService)),
    ) -> Result[ActionRespVO]:
        response.headers["Cache-Control"] = "no-store"
        return Result.success(data=await service.withdraw(req))

    @staticmethod
    @bpm_router.put("/instance/terminate", summary="终止失效申请")
    @RoutePolicy(
        realm=SecurityRealm.ACCOUNT,
        domain="admin",
        permission_mode="all",
        permissions=TERMINATE,
        roles=("super_admin",),
    )
    @AccessLogPolicy(enabled=False)
    async def instance_terminate(
        response: Response,
        req: TerminateReqVO,
        service: BpmActionService = Depends(DiDependency(BpmActionService)),
    ) -> Result[ActionRespVO]:
        response.headers["Cache-Control"] = "no-store"
        return Result.success(data=await service.terminate(req))
