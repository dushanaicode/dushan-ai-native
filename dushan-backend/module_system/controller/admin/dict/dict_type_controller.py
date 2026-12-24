from fastapi import APIRouter, Depends, Query
from fastapi.responses import StreamingResponse

from framework.common.contracts import SnowflakeIdStr
from framework.common.exception import ServiceException
from framework.common.page import PageResult
from framework.common.schemas.request import IdListReqVO, IdReqVO, UpdateStatusReqVO
from framework.common.utils import ConversionUtils
from framework.starter_di.public import (
    DiDependency,
)
from framework.starter_excel.public import (
    ExcelWriter,
)
from framework.starter_i18n.public import I18nTranslator
from framework.starter_security.public import (
    SecurityRealm,
)
from framework.starter_web.public import (
    FileResult,
    RequestContext,
    Result,
    RoutePolicy,
)
from module_system.controller.admin.dict.vo.type.dict_type_export_req_vo import DictTypeExportReqVO
from module_system.controller.admin.dict.vo.type.dict_type_page_req_vo import DictTypePageReqVO
from module_system.controller.admin.dict.vo.type.dict_type_resp_vo import DictTypeRespVO
from module_system.controller.admin.dict.vo.type.dict_type_save_req_vo import DictTypeSaveReqVO
from module_system.controller.admin.dict.vo.type.dict_type_simple_resp_vo import (
    DictTypeSimpleRespVO,
)
from module_system.dal.dataobject.dict.dict_type_do import DictTypeDO
from module_system.definitions.constants.error_code_constants import ErrorCodeConstants
from module_system.service.dict.dict_type_service import DictTypeService

dict_type_controller = APIRouter(prefix="/dict/type", tags=["System - 字典类型管理"])


class DictTypeController:
    @staticmethod
    def _display_item[VO: (DictTypeSimpleRespVO, DictTypeRespVO)](
        item: DictTypeDO, model: type[VO], translator: I18nTranslator
    ) -> VO:
        # 仅翻译列表中的预置原名，编辑详情、备注和持久化对象保留原值。
        result = model.model_validate(item)
        if item.creator in ("admin", "system"):
            key = f"dict_type.{item.type}"
            if translator.catalog.resolve(key, "zh-CN") == item.name:
                result.name = translator.translate_any_scope(
                    key, RequestContext.current().accept_language, default=item.name
                )
        return result

    @staticmethod
    @dict_type_controller.post("/create", summary="创建字典类型")
    @RoutePolicy(
        permissions=("system:dict:create",),
        realm=SecurityRealm.ACCOUNT,
        roles=("super_admin",),
    )
    async def create_dict_type(
        create_req_vo: DictTypeSaveReqVO,
        dict_type_service: DictTypeService = Depends(DiDependency(DictTypeService)),
    ) -> Result[SnowflakeIdStr]:
        id = await dict_type_service.create_dict_type(create_req_vo)
        return Result.success(data=id)

    @staticmethod
    @dict_type_controller.put("/update", summary="修改字典类型")
    @RoutePolicy(
        permissions=("system:dict:update",),
        realm=SecurityRealm.ACCOUNT,
        roles=("super_admin",),
    )
    async def update_dict_type(
        update_req_vo: DictTypeSaveReqVO,
        dict_type_service: DictTypeService = Depends(DiDependency(DictTypeService)),
    ) -> Result[bool]:
        await dict_type_service.update_dict_type(update_req_vo)
        return Result.success(data=True)

    @staticmethod
    @dict_type_controller.put("/update-status", summary="修改字典类型状态")
    @RoutePolicy(
        permissions=("system:dict:update",),
        realm=SecurityRealm.ACCOUNT,
        roles=("super_admin",),
    )
    async def update_status(
        req_vo: UpdateStatusReqVO, service: DictTypeService = Depends(DiDependency(DictTypeService))
    ) -> Result[bool]:
        await service.update_status(req_vo.id, req_vo.status)
        return Result.success(data=True)

    @staticmethod
    @dict_type_controller.delete("/delete", summary="删除字典类型")
    @RoutePolicy(
        permissions=("system:dict:delete",),
        realm=SecurityRealm.ACCOUNT,
        roles=("super_admin",),
    )
    async def delete_dict_type(
        req_vo: IdReqVO = Query(),
        dict_type_service: DictTypeService = Depends(DiDependency(DictTypeService)),
    ) -> Result[bool]:
        await dict_type_service.delete_dict_type(req_vo.id)
        return Result.success(data=True)

    @staticmethod
    @dict_type_controller.delete("/delete-list", summary="批量删除字典类型")
    @RoutePolicy(
        permissions=("system:dict:delete",),
        realm=SecurityRealm.ACCOUNT,
        roles=("super_admin",),
    )
    async def delete_dict_type_batch(
        req_vo: IdListReqVO = Query(),
        dict_type_service: DictTypeService = Depends(DiDependency(DictTypeService)),
    ) -> Result[int]:
        deleted_count = await dict_type_service.delete_dict_type_batch(req_vo.ids)
        return Result.success(data=deleted_count)

    @staticmethod
    @dict_type_controller.get("/page", summary="获得字典类型分页列表")
    @RoutePolicy(
        permissions=("system:dict:query",),
        realm=SecurityRealm.ACCOUNT,
        roles=("super_admin",),
    )
    async def page_dict_types(
        page_req_vo: DictTypePageReqVO = Query(),
        dict_type_service: DictTypeService = Depends(DiDependency(DictTypeService)),
        translator: I18nTranslator = Depends(DiDependency(I18nTranslator)),
    ) -> Result[PageResult[DictTypeRespVO]]:
        page_result: PageResult[DictTypeDO] = await dict_type_service.get_dict_type_page(
            page_req_vo
        )
        resp_vo = page_result.map(
            lambda item: DictTypeController._display_item(item, DictTypeRespVO, translator)
        )
        return Result.success(data=resp_vo)

    @staticmethod
    @dict_type_controller.get("/get", summary="查询字典类型详细")
    @RoutePolicy(
        permissions=("system:dict:query",),
        realm=SecurityRealm.ACCOUNT,
        roles=("super_admin",),
    )
    async def get_dict_type(
        req_vo: IdReqVO = Query(),
        dict_type_service: DictTypeService = Depends(DiDependency(DictTypeService)),
    ) -> Result[DictTypeRespVO]:
        dict_type = await dict_type_service.get_dict_type_by_id(req_vo.id)
        if dict_type is None:
            raise ServiceException(ErrorCodeConstants.DICT_TYPE_NOT_EXISTS)
        resp = DictTypeRespVO.model_validate(dict_type)
        return Result.success(data=resp)

    @staticmethod
    @dict_type_controller.get("/simple-list", summary="获得全部字典类型列表")
    @RoutePolicy(realm=SecurityRealm.ACCOUNT)
    async def get_simple_dict_type_list(
        dict_type_service: DictTypeService = Depends(DiDependency(DictTypeService)),
        translator: I18nTranslator = Depends(DiDependency(I18nTranslator)),
    ) -> Result[list[DictTypeSimpleRespVO]]:
        list_do = await dict_type_service.get_dict_type_list()
        simple_list = [
            DictTypeController._display_item(item, DictTypeSimpleRespVO, translator)
            for item in list_do
        ]
        return Result.success(data=simple_list)

    @staticmethod
    @dict_type_controller.get("/export-fields", summary="获取字典类型可导出字段列表")
    @RoutePolicy(
        permissions=("system:dict:export",),
        realm=SecurityRealm.ACCOUNT,
        roles=("super_admin",),
    )
    async def get_export_user_fields() -> Result[list[dict[str, str]]]:
        export_fields = ExcelWriter.export_fields(DictTypeRespVO)
        return Result.success(data=export_fields)

    @staticmethod
    @dict_type_controller.get(
        "/export-excel", summary="导出数据类型", response_class=StreamingResponse
    )
    @RoutePolicy(
        permissions=("system:dict:export",),
        realm=SecurityRealm.ACCOUNT,
        roles=("super_admin",),
    )
    async def export_dict_type_excel(
        page_req_vo: DictTypeExportReqVO = Query(),
        dict_type_service: DictTypeService = Depends(DiDependency(DictTypeService)),
        excel_writer: ExcelWriter = Depends(DiDependency(ExcelWriter)),
        files: FileResult = Depends(DiDependency(FileResult)),
    ) -> StreamingResponse:
        excel_writer.prepare_export_query(page_req_vo)
        page_result: PageResult[DictTypeDO] = await dict_type_service.get_dict_type_page(
            page_req_vo
        )
        excel_list: list[DictTypeRespVO] = ConversionUtils.list_to_vo_list(
            page_result.items, DictTypeRespVO
        )
        filename = "字典类型"
        file_data = await excel_writer.write(
            "数据", DictTypeRespVO, excel_list, fields=page_req_vo.fields
        )
        return files.excel_stream(file_data, file_name=f"{filename}.xlsx")
