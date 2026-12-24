from operator import attrgetter

from fastapi import APIRouter, Depends, Query

from framework.common.contracts import SnowflakeIdStr
from framework.common.enums import StatusEnum
from framework.common.exception import ServiceException
from framework.common.schemas.request import IdListReqVO, IdReqVO, UpdateStatusReqVO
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
from module_system.controller.admin.permission.vo.menu.menu_list_req_vo import MenuListReqVO
from module_system.controller.admin.permission.vo.menu.menu_resp_vo import MenuRespVO
from module_system.controller.admin.permission.vo.menu.menu_save_vo import MenuSaveVO
from module_system.controller.admin.permission.vo.menu.menu_simple_resp_vo import MenuSimpleRespVO
from module_system.definitions.constants.error_code_constants import ErrorCodeConstants
from module_system.service.permission.menu_hierarchy import index_menus_by_id
from module_system.service.permission.menu_service import MenuService
from module_system.service.permission.system_access_policy_service import (
    SystemAccessPolicyService,
)

menu_controller = APIRouter(prefix="/permission/menu", tags=["System - 菜单管理"])


class MenuController:
    @staticmethod
    @menu_controller.post("/create", summary="创建菜单")
    @RoutePolicy(
        permissions=("system:permission:menu:create",),
        roles=("super_admin",),
        realm=SecurityRealm.ACCOUNT,
    )
    async def create_menu(
        create_req_vo: MenuSaveVO,
        menu_service: MenuService = Depends(DiDependency(MenuService)),
    ) -> Result[SnowflakeIdStr]:
        id = await menu_service.create_menu(create_req_vo)
        return Result.success(data=id)

    @staticmethod
    @menu_controller.put("/update", summary="修改菜单")
    @RoutePolicy(
        permissions=("system:permission:menu:update",),
        roles=("super_admin",),
        realm=SecurityRealm.ACCOUNT,
    )
    async def update_menu(
        update_req_vo: MenuSaveVO,
        menu_service: MenuService = Depends(DiDependency(MenuService)),
    ) -> Result[bool]:
        await menu_service.update_menu(update_req_vo)
        return Result.success(data=True)

    @staticmethod
    @menu_controller.put("/update-status", summary="修改菜单状态")
    @RoutePolicy(
        permissions=("system:permission:menu:update",),
        roles=("super_admin",),
        realm=SecurityRealm.ACCOUNT,
    )
    async def update_status(
        req_vo: UpdateStatusReqVO,
        service: MenuService = Depends(DiDependency(MenuService)),
    ) -> Result[bool]:
        await service.update_status(req_vo.id, req_vo.status)
        return Result.success(data=True)

    @staticmethod
    @menu_controller.delete("/delete", summary="删除菜单")
    @RoutePolicy(
        permissions=("system:permission:menu:delete",),
        roles=("super_admin",),
        realm=SecurityRealm.ACCOUNT,
    )
    async def delete_menu(
        req_vo: IdReqVO = Query(),
        menu_service: MenuService = Depends(DiDependency(MenuService)),
    ) -> Result[bool]:
        await menu_service.delete_menu(req_vo.id)
        return Result.success(data=True)

    @staticmethod
    @menu_controller.delete("/delete-list", summary="批量删除菜单")
    @RoutePolicy(
        permissions=("system:permission:menu:delete",),
        roles=("super_admin",),
        realm=SecurityRealm.ACCOUNT,
    )
    async def delete_menu_batch(
        req_vo: IdListReqVO = Query(),
        menu_service: MenuService = Depends(DiDependency(MenuService)),
    ) -> Result[int]:
        deleted_count = await menu_service.delete_menu_batch(req_vo.ids)
        return Result.success(data=deleted_count)

    @staticmethod
    @menu_controller.get("/list", summary="获取菜单列表")
    @RoutePolicy(
        permissions=("system:permission:menu:query",),
        roles=("super_admin",),
        realm=SecurityRealm.ACCOUNT,
    )
    async def get_menu_list(
        req_vo: MenuListReqVO = Query(),
        menu_service: MenuService = Depends(DiDependency(MenuService)),
    ) -> Result[list[MenuRespVO]]:
        menus = await menu_service.get_menu_list_by_req(req_vo)
        menus.sort(key=attrgetter("sort"))
        resp_list = [MenuRespVO.model_validate(m) for m in menus]
        return Result.success(data=resp_list)

    @staticmethod
    @menu_controller.get("/simple-list", summary="获取菜单精简信息列表")
    @RoutePolicy(realm=SecurityRealm.ACCOUNT)
    async def get_menu_simple_list(
        menu_service: MenuService = Depends(DiDependency(MenuService)),
        access_policy: SystemAccessPolicyService = Depends(DiDependency(SystemAccessPolicyService)),
    ) -> Result[list[MenuSimpleRespVO]]:
        req = MenuListReqVO(status=StatusEnum.ENABLE.code)
        raw_menus = await menu_service.get_menu_list_by_req(req)
        orig_by_id = index_menus_by_id(raw_menus)
        menus = await menu_service.filter_simple_menus(raw_menus)
        menus.sort(key=attrgetter("sort"))
        resp_list = [
            MenuSimpleRespVO(
                id=menu.id,
                name=menu.name,
                parent_id=menu.parent_id,
                kind=menu.kind,
                delegatable=access_policy.is_delegatable_menu(orig_by_id[menu.id]),
                url=menu.url,
                data_permission=menu.data_permission,
            )
            for menu in menus
        ]
        return Result.success(data=resp_list)

    @staticmethod
    @menu_controller.get("/get", summary="获取菜单信息")
    @RoutePolicy(
        permissions=("system:permission:menu:query",),
        roles=("super_admin",),
        realm=SecurityRealm.ACCOUNT,
    )
    async def get_menu(
        req_vo: IdReqVO = Query(),
        menu_service: MenuService = Depends(DiDependency(MenuService)),
    ) -> Result[MenuRespVO]:
        menu = await menu_service.get_menu(req_vo.id)
        if menu is None:
            raise ServiceException(ErrorCodeConstants.MENU_NOT_EXISTS)
        resp = MenuRespVO.model_validate(menu)
        return Result.success(data=resp)
