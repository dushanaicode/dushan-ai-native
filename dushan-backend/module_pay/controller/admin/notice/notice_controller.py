from fastapi import APIRouter, Depends, Query, Response

from framework.starter_di.public import DiDependency
from framework.starter_security.public import SecurityRealm
from framework.starter_web.public import AccessLogPolicy, Result, RoutePolicy
from module_pay.controller.admin.notice.vo.pay_notice_detail_resp_vo import PayNoticeDetailRespVO
from module_pay.controller.admin.notice.vo.pay_notice_page_req_vo import PayNoticePageReqVO
from module_pay.controller.admin.notice.vo.pay_notice_resp_vo import PayNoticeRespVO
from module_pay.controller.app.order.vo.pay_id_req_vo import PayIdReqVO
from module_pay.controller.app.order.vo.pay_page_resp_vo import PayPageRespVO
from module_pay.controller.app.order.vo.pay_version_req_vo import PayVersionReqVO
from module_pay.definitions.constants.pay_permissions import PayPermissions as Perm
from module_pay.service.pay_notice_service import PayNoticeService
from module_pay.service.pay_query_service import PayQueryService

notice_router = APIRouter(prefix="/notice", tags=["通知 / Notices"])


class NoticeController:
    @staticmethod
    @notice_router.get("/page", summary="分页查询支付通知")
    @RoutePolicy(realm=SecurityRealm.ACCOUNT, domain="admin", permissions=(Perm.NOTICE_QUERY,))
    @AccessLogPolicy(enabled=False)
    async def page(
        response: Response,
        req: PayNoticePageReqVO = Query(),
        query: PayQueryService = Depends(DiDependency(PayQueryService)),
    ) -> Result[PayPageRespVO[PayNoticeRespVO]]:
        response.headers["Cache-Control"] = "no-store"
        return Result.success(data=await query.notice_page(req))

    @staticmethod
    @notice_router.get("/get", summary="查看支付通知")
    @RoutePolicy(realm=SecurityRealm.ACCOUNT, domain="admin", permissions=(Perm.NOTICE_QUERY,))
    @AccessLogPolicy(enabled=False)
    async def get(
        response: Response,
        req: PayIdReqVO = Query(),
        query: PayQueryService = Depends(DiDependency(PayQueryService)),
    ) -> Result[PayNoticeDetailRespVO]:
        response.headers["Cache-Control"] = "no-store"
        return Result.success(data=await query.notice_detail(req.id))

    @staticmethod
    @notice_router.post("/retry", summary="重新发送支付通知")
    @RoutePolicy(
        realm=SecurityRealm.ACCOUNT,
        domain="admin",
        permissions=(
            Perm.NOTICE_QUERY,
            Perm.NOTICE_RETRY,
        ),
    )
    @AccessLogPolicy(enabled=False)
    async def retry(
        response: Response,
        req: PayVersionReqVO,
        query: PayQueryService = Depends(DiDependency(PayQueryService)),
        notices: PayNoticeService = Depends(DiDependency(PayNoticeService)),
    ) -> Result[PayNoticeRespVO]:
        response.headers["Cache-Control"] = "no-store"
        await notices.retry(req)
        return Result.success(data=await query.notice(req.id))
