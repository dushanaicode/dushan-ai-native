from fastapi import APIRouter, Body, Depends, Form, Query
from fastapi.responses import StreamingResponse

from framework.common.contracts import SnowflakeIdStr
from framework.common.enums import StatusEnum
from framework.common.exception import IllegalArgumentException
from framework.common.page import PageResult
from framework.common.schemas.request import IdListReqVO, IdReqVO
from framework.starter_di.public import (
    DiDependency,
)
from framework.starter_excel.public import (
    ExcelProviders,
    ExcelReader,
    ExcelWriter,
)
from framework.starter_security.public import (
    SecurityRealm,
)
from framework.starter_web.public import (
    AccessLogPolicy,
    FileResult,
    Result,
    RoutePolicy,
)
from module_system.controller.admin.user.vo.user.user_create_req_vo import UserCreateReqVO
from module_system.controller.admin.user.vo.user.user_export_req_vo import UserExportReqVO
from module_system.controller.admin.user.vo.user.user_import_excel_vo import UserImportExcelVO
from module_system.controller.admin.user.vo.user.user_import_req_vo import UserImportReqVO
from module_system.controller.admin.user.vo.user.user_import_resp_vo import UserImportRespVO
from module_system.controller.admin.user.vo.user.user_page_req_vo import UserPageReqVO
from module_system.controller.admin.user.vo.user.user_resp_vo import UserRespVO
from module_system.controller.admin.user.vo.user.user_simple_page_req_vo import (
    UserSimplePageReqVO,
)
from module_system.controller.admin.user.vo.user.user_simple_resp_vo import UserSimpleRespVO
from module_system.controller.admin.user.vo.user.user_update_password_req_vo import (
    UserUpdatePasswordReqVO,
)
from module_system.controller.admin.user.vo.user.user_update_req_vo import UserUpdateReqVO
from module_system.controller.admin.user.vo.user.user_update_status_req_vo import (
    UserUpdateStatusReqVO,
)
from module_system.convert.user.user_convert import UserConvert
from module_system.dal.dataobject.dept.dept_do import DeptDO
from module_system.dal.dataobject.user.admin_user_do import AdminUserDO
from module_system.definitions.enums.common.common_sex_enum import CommonSexEnum
from module_system.service.dept.dept_service import DeptService
from module_system.service.user.admin_user_service import AdminUserService
from module_system.spi.dept.post_info_provider_adapter import PostInfoProviderAdapter

user_controller = APIRouter(prefix="/user", tags=["System - 用户管理"])


class UserController:
    _MAX_SIMPLE_LIST_IDS = 100

    @staticmethod
    @user_controller.post("/create", summary="新增员工用户")
    @RoutePolicy(permissions=("system:user:create",), realm=SecurityRealm.ACCOUNT)
    async def create_user(
        req_vo: UserCreateReqVO = Body(...),
        user_service: AdminUserService = Depends(DiDependency(AdminUserService)),
    ) -> Result[SnowflakeIdStr]:
        user_id: int = await user_service.create_user(req_vo)
        return Result.success(data=user_id)

    @staticmethod
    @user_controller.put("/update", summary="修改员工用户")
    @RoutePolicy(permissions=("system:user:update",), realm=SecurityRealm.ACCOUNT)
    async def update_user(
        req_vo: UserUpdateReqVO = Body(...),
        user_service: AdminUserService = Depends(DiDependency(AdminUserService)),
    ) -> Result[bool]:
        await user_service.update_user(req_vo)
        return Result.success(data=True)

    @staticmethod
    @user_controller.delete("/delete", summary="删除员工用户")
    @RoutePolicy(permissions=("system:user:delete",), realm=SecurityRealm.ACCOUNT)
    async def delete_user(
        req_vo: IdReqVO = Query(),
        user_service: AdminUserService = Depends(DiDependency(AdminUserService)),
    ) -> Result[bool]:
        await user_service.delete_user(req_vo.id)
        return Result.success(data=True)

    @staticmethod
    @user_controller.delete("/delete-list", summary="批量删除员工用户")
    @RoutePolicy(permissions=("system:user:delete",), realm=SecurityRealm.ACCOUNT)
    async def delete_user_batch(
        req_vo: IdListReqVO = Query(),
        user_service: AdminUserService = Depends(DiDependency(AdminUserService)),
    ) -> Result[int]:
        deleted_count = await user_service.delete_user_batch(req_vo.ids)
        return Result.success(data=deleted_count)

    @staticmethod
    @user_controller.put("/update-password", summary="重置员工用户密码")
    @RoutePolicy(
        permissions=("system:user:update-password",),
        realm=SecurityRealm.ACCOUNT,
    )
    async def update_user_password(
        req_vo: UserUpdatePasswordReqVO = Body(...),
        user_service: AdminUserService = Depends(DiDependency(AdminUserService)),
    ) -> Result[bool]:
        await user_service.update_user_password(req_vo.id, req_vo.password)
        return Result.success(data=True)

    @staticmethod
    @user_controller.put("/update-status", summary="修改员工用户状态")
    @RoutePolicy(permissions=("system:user:update",), realm=SecurityRealm.ACCOUNT)
    async def update_user_status(
        req_vo: UserUpdateStatusReqVO = Body(...),
        user_service: AdminUserService = Depends(DiDependency(AdminUserService)),
    ) -> Result[bool]:
        await user_service.update_user_status(req_vo.id, req_vo.status)
        return Result.success(data=True)

    @staticmethod
    @user_controller.get("/page", summary="获得员工用户分页列表")
    @RoutePolicy(permissions=("system:user:query",), realm=SecurityRealm.ACCOUNT)
    async def get_user_page(
        page_req_vo: UserPageReqVO = Query(),
        user_service: AdminUserService = Depends(DiDependency(AdminUserService)),
        dept_service: DeptService = Depends(DiDependency(DeptService)),
    ) -> Result[PageResult[UserRespVO]]:
        """分页查询用户并补充部门名称，保留原查询总数。"""
        page_result: PageResult[AdminUserDO] = await user_service.get_user_page(page_req_vo)
        dept_map: dict[int, DeptDO] = await dept_service.get_dept_map(
            [user.dept_id for user in page_result.items if user.dept_id]
        )
        return Result.success(
            data=page_result.map(lambda user: UserConvert.convert(user, dept_map.get(user.dept_id)))
        )

    @staticmethod
    @user_controller.get(
        "/simple-list",
        summary="获取员工用户精简信息列表",
        description="只包含被开启的用户，主要用于前端的下拉选项",
    )
    @RoutePolicy(realm=SecurityRealm.ACCOUNT)
    async def get_simple_user_list(
        user_service: AdminUserService = Depends(DiDependency(AdminUserService)),
        dept_service: DeptService = Depends(DiDependency(DeptService)),
    ) -> Result[list[UserSimpleRespVO]]:
        list_data: list[AdminUserDO] = await user_service.get_user_list_by_status(
            StatusEnum.ENABLE.code
        )
        dept_map: dict[int, DeptDO] = await dept_service.get_dept_map(
            [user.dept_id for user in list_data if user.dept_id]
        )
        simple_list: list[UserSimpleRespVO] = UserConvert.convert_simple_list(list_data, dept_map)
        return Result.success(data=simple_list)

    @staticmethod
    @user_controller.get(
        "/simple-page",
        summary="按姓名或账号查找员工用户",
        description="按当前数据范围分页查询启用员工的最小展示字段，用于选人组件，不要求完整用户查询权限",
    )
    @RoutePolicy(realm=SecurityRealm.ACCOUNT)
    @AccessLogPolicy(enabled=False)
    async def get_simple_user_page(
        page_req_vo: UserSimplePageReqVO = Query(),
        user_service: AdminUserService = Depends(DiDependency(AdminUserService)),
        dept_service: DeptService = Depends(DiDependency(DeptService)),
    ) -> Result[PageResult[UserSimpleRespVO]]:
        page_result: PageResult[AdminUserDO] = await user_service.get_simple_user_page(page_req_vo)
        dept_map: dict[int, DeptDO] = await dept_service.get_dept_map(
            [user.dept_id for user in page_result.items if user.dept_id]
        )
        simple_items = UserConvert.convert_simple_list(page_result.items, dept_map)
        return Result.success(data=PageResult(items=simple_items, total=page_result.total))

    @staticmethod
    @user_controller.get(
        "/simple-list-by-ids",
        summary="按编号批量获得员工用户精简信息",
        description="按当前数据范围批量回显已选员工最小展示字段，单次最多查询 100 个编号",
    )
    @RoutePolicy(realm=SecurityRealm.ACCOUNT)
    @AccessLogPolicy(enabled=False)
    async def get_simple_user_list_by_ids(
        req_vo: IdListReqVO = Query(),
        user_service: AdminUserService = Depends(DiDependency(AdminUserService)),
        dept_service: DeptService = Depends(DiDependency(DeptService)),
    ) -> Result[list[UserSimpleRespVO]]:
        if len(req_vo.ids) > UserController._MAX_SIMPLE_LIST_IDS:
            raise IllegalArgumentException(
                msg="单次最多查询 {} 个用户编号",
                message_key="system.user.query_limit",
                format_args=(UserController._MAX_SIMPLE_LIST_IDS,),
            )
        users: list[AdminUserDO] = await user_service.get_user_list(req_vo.ids)
        dept_map: dict[int, DeptDO] = await dept_service.get_dept_map(
            [user.dept_id for user in users if user.dept_id]
        )
        return Result.success(data=UserConvert.convert_simple_list(users, dept_map))

    @staticmethod
    @user_controller.get("/get", summary="获得员工用户详情")
    @RoutePolicy(permissions=("system:user:query",), realm=SecurityRealm.ACCOUNT)
    async def get_user(
        req_vo: IdReqVO = Query(),
        user_service: AdminUserService = Depends(DiDependency(AdminUserService)),
        dept_service: DeptService = Depends(DiDependency(DeptService)),
    ) -> Result[UserRespVO]:
        user: AdminUserDO | None = await user_service.get_user(req_vo.id)
        if user is None:
            return Result.success(data=None)
        dept: DeptDO | None = await dept_service.get_dept(user.dept_id)
        user_resp: UserRespVO = UserConvert.convert(user, dept)
        return Result.success(data=user_resp)

    @staticmethod
    @user_controller.get("/export-fields", summary="获取员工用户可导出字段列表")
    @RoutePolicy(permissions=("system:user:export",), realm=SecurityRealm.ACCOUNT)
    async def get_export_user_fields() -> Result[list[dict[str, str]]]:
        export_fields = ExcelWriter.export_fields(UserRespVO)
        return Result.success(data=export_fields)

    @staticmethod
    @user_controller.get("/export-excel", summary="导出员工用户", response_class=StreamingResponse)
    @RoutePolicy(permissions=("system:user:export",), realm=SecurityRealm.ACCOUNT)
    async def export_user_list(
        page_req_vo: UserExportReqVO = Query(),
        user_service: AdminUserService = Depends(DiDependency(AdminUserService)),
        dept_service: DeptService = Depends(DiDependency(DeptService)),
        excel_writer: ExcelWriter = Depends(DiDependency(ExcelWriter)),
        files: FileResult = Depends(DiDependency(FileResult)),
        posts: PostInfoProviderAdapter = Depends(DiDependency(PostInfoProviderAdapter)),
    ) -> StreamingResponse:
        """导出符合筛选条件的用户列表。"""
        excel_providers = ExcelProviders(posts=posts)
        excel_writer.prepare_export_query(page_req_vo)
        list_data_page: PageResult[AdminUserDO] = await user_service.get_user_page(page_req_vo)
        list_data: list[AdminUserDO] = list_data_page.items
        dept_map: dict[int, DeptDO] = await dept_service.get_dept_map(
            [user.dept_id for user in list_data if user.dept_id]
        )
        user_resp_list = UserConvert.convert_list(list_data, dept_map)
        filename = "用户数据"
        file_data = await excel_writer.write(
            "数据", UserRespVO, user_resp_list, providers=excel_providers, fields=page_req_vo.fields
        )
        return files.excel_stream(file_data, file_name=f"{filename}.xlsx")

    @staticmethod
    @user_controller.get("/get-import-template", summary="获得员工用户导入模板")
    @RoutePolicy(realm=SecurityRealm.ACCOUNT)
    async def import_template(
        excel_writer: ExcelWriter = Depends(DiDependency(ExcelWriter)),
        files: FileResult = Depends(DiDependency(FileResult)),
    ) -> StreamingResponse:
        filename = "用户导入模板"
        list_data: list[UserImportExcelVO] = [
            UserImportExcelVO(
                username="dushan1",
                dept_id=None,
                email="ds1@example.com",
                mobile="15666666666",
                nickname="渡山1",
                status=StatusEnum.ENABLE.code,
                sex=CommonSexEnum.FEMALE.code,
            ),
            UserImportExcelVO(
                username="dushan2",
                dept_id=None,
                email="ds2@example.com",
                mobile="15777777777",
                nickname="渡山2",
                status=StatusEnum.DISABLE.code,
                sex=CommonSexEnum.MALE.code,
            ),
        ]
        file_data = await excel_writer.write("用户列表", UserImportExcelVO, list_data)
        return files.excel_stream(file_data, file_name=f"{filename}.xlsx")

    @staticmethod
    @user_controller.post("/import", summary="导入员工用户")
    @RoutePolicy(permissions=("system:user:import",), realm=SecurityRealm.ACCOUNT)
    async def import_excel(
        req_vo: UserImportReqVO = Form(media_type="multipart/form-data"),
        user_service: AdminUserService = Depends(DiDependency(AdminUserService)),
        excel_reader: ExcelReader = Depends(DiDependency(ExcelReader)),
    ) -> Result[UserImportRespVO]:
        file = req_vo.file
        update_support = req_vo.update_support
        import_users: list[UserImportExcelVO] = await excel_reader.read(file, UserImportExcelVO)
        import_resp: UserImportRespVO = await user_service.import_user_list(
            import_users, update_support
        )
        return Result.success(data=import_resp)
