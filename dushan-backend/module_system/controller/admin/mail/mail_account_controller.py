from fastapi import APIRouter, Depends, Query
from fastapi.responses import StreamingResponse

from framework.common.contracts import SnowflakeIdStr
from framework.common.exception import ServiceException
from framework.common.page import PageResult
from framework.common.schemas.request import IdListReqVO, IdReqVO
from framework.starter_di.public import (
    DiDependency,
)
from framework.starter_excel.public import (
    ExcelWriter,
)
from framework.starter_security.public import (
    SecurityRealm,
)
from framework.starter_web.public import (
    FileResult,
    Result,
    RoutePolicy,
)
from module_system.controller.admin.mail.vo.account.mail_account_export_req_vo import (
    MailAccountExportReqVO,
)
from module_system.controller.admin.mail.vo.account.mail_account_page_req_vo import (
    MailAccountPageReqVO,
)
from module_system.controller.admin.mail.vo.account.mail_account_resp_vo import MailAccountRespVO
from module_system.controller.admin.mail.vo.account.mail_account_save_req_vo import (
    MailAccountSaveReqVO,
)
from module_system.controller.admin.mail.vo.account.mail_account_simple_resp_vo import (
    MailAccountSimpleRespVO,
)
from module_system.dal.dataobject.mail.mail_account_do import MailAccountDO
from module_system.definitions.constants.error_code_constants import ErrorCodeConstants
from module_system.service.mail.mail_account_service import MailAccountService

mail_account_controller = APIRouter(prefix="/mail/account", tags=["System - 邮箱账号管理"])


class MailAccountController:
    @staticmethod
    @mail_account_controller.post("/create", summary="创建邮箱账号")
    @RoutePolicy(
        permissions=("system:mail:account:create",),
        realm=SecurityRealm.ACCOUNT,
        roles=("super_admin",),
    )
    async def create_mail_account(
        create_req_vo: MailAccountSaveReqVO,
        mail_account_service: MailAccountService = Depends(DiDependency(MailAccountService)),
    ) -> Result[SnowflakeIdStr]:
        account_id = await mail_account_service.create_mail_account(create_req_vo)
        return Result.success(data=account_id)

    @staticmethod
    @mail_account_controller.put("/update", summary="修改邮箱账号")
    @RoutePolicy(
        permissions=("system:mail:account:update",),
        realm=SecurityRealm.ACCOUNT,
        roles=("super_admin",),
    )
    async def update_mail_account(
        update_req_vo: MailAccountSaveReqVO,
        mail_account_service: MailAccountService = Depends(DiDependency(MailAccountService)),
    ) -> Result[bool]:
        await mail_account_service.update_mail_account(update_req_vo)
        return Result.success(data=True)

    @staticmethod
    @mail_account_controller.delete("/delete", summary="删除邮箱账号")
    @RoutePolicy(
        permissions=("system:mail:account:delete",),
        realm=SecurityRealm.ACCOUNT,
        roles=("super_admin",),
    )
    async def delete_mail_account(
        req_vo: IdReqVO = Query(),
        mail_account_service: MailAccountService = Depends(DiDependency(MailAccountService)),
    ) -> Result[bool]:
        await mail_account_service.delete_mail_account(req_vo.id)
        return Result.success(data=True)

    @staticmethod
    @mail_account_controller.delete("/delete-list", summary="批量删除邮箱账号")
    @RoutePolicy(
        permissions=("system:mail:account:delete",),
        realm=SecurityRealm.ACCOUNT,
        roles=("super_admin",),
    )
    async def delete_mail_account_batch(
        req_vo: IdListReqVO = Query(),
        mail_account_service: MailAccountService = Depends(DiDependency(MailAccountService)),
    ) -> Result[int]:
        deleted_count = await mail_account_service.delete_mail_account_batch(req_vo.ids)
        return Result.success(data=deleted_count)

    @staticmethod
    @mail_account_controller.get("/get", summary="获得邮箱账号")
    @RoutePolicy(
        permissions=("system:mail:account:query",),
        realm=SecurityRealm.ACCOUNT,
        roles=("super_admin",),
    )
    async def get_mail_account(
        req_vo: IdReqVO = Query(),
        mail_account_service: MailAccountService = Depends(DiDependency(MailAccountService)),
    ) -> Result[MailAccountRespVO]:
        account = await mail_account_service.get_mail_account(req_vo.id)
        if account is None:
            raise ServiceException(ErrorCodeConstants.MAIL_ACCOUNT_NOT_EXISTS)
        resp = MailAccountRespVO.model_validate(account)
        return Result.success(data=resp)

    @staticmethod
    @mail_account_controller.get("/page", summary="获得邮箱账号分页")
    @RoutePolicy(
        permissions=("system:mail:account:query",),
        realm=SecurityRealm.ACCOUNT,
        roles=("super_admin",),
    )
    async def get_mail_account_page(
        page_req_vo: MailAccountPageReqVO = Query(),
        mail_account_service: MailAccountService = Depends(DiDependency(MailAccountService)),
    ) -> Result[PageResult[MailAccountRespVO]]:
        page_result: PageResult[MailAccountDO] = await mail_account_service.get_mail_account_page(
            page_req_vo
        )
        resp_vo: PageResult[MailAccountRespVO] = page_result.convert(MailAccountRespVO)
        return Result.success(data=resp_vo)

    @staticmethod
    @mail_account_controller.get("/export-fields", summary="获取邮箱账号可导出字段列表")
    @RoutePolicy(
        permissions=("system:mail:account:export",),
        realm=SecurityRealm.ACCOUNT,
        roles=("super_admin",),
    )
    async def get_export_mail_account_fields() -> Result[list[dict[str, str]]]:
        export_fields = ExcelWriter.export_fields(MailAccountRespVO)
        return Result.success(data=export_fields)

    @staticmethod
    @mail_account_controller.get(
        "/export-excel", summary="导出邮箱账号", response_class=StreamingResponse
    )
    @RoutePolicy(
        permissions=("system:mail:account:export",),
        realm=SecurityRealm.ACCOUNT,
        roles=("super_admin",),
    )
    async def export_mail_account_list(
        page_req_vo: MailAccountExportReqVO = Query(),
        mail_account_service: MailAccountService = Depends(DiDependency(MailAccountService)),
        excel_writer: ExcelWriter = Depends(DiDependency(ExcelWriter)),
        files: FileResult = Depends(DiDependency(FileResult)),
    ) -> StreamingResponse:
        excel_writer.prepare_export_query(page_req_vo)
        page_result: PageResult[MailAccountDO] = await mail_account_service.get_mail_account_page(
            page_req_vo
        )
        list_data = page_result.items
        resp_list: list[MailAccountRespVO] = [
            MailAccountRespVO.model_validate(item) for item in list_data
        ]
        filename = "邮箱账号数据"
        file_data = await excel_writer.write(
            "数据",
            MailAccountRespVO,
            resp_list,
            fields=page_req_vo.fields,
        )
        return files.excel_stream(file_data, file_name=f"{filename}.xlsx")

    @staticmethod
    @mail_account_controller.get("/simple-list", summary="获得邮箱账号精简列表")
    @RoutePolicy(
        permissions=("system:mail:account:query",),
        realm=SecurityRealm.ACCOUNT,
        roles=("super_admin",),
    )
    async def get_simple_mail_account_list(
        mail_account_service: MailAccountService = Depends(DiDependency(MailAccountService)),
    ) -> Result[list[MailAccountSimpleRespVO]]:
        accounts = await mail_account_service.get_mail_account_list()
        simple_list = [MailAccountSimpleRespVO.model_validate(item) for item in accounts]
        return Result.success(data=simple_list)
