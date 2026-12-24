from fastapi import APIRouter, Depends, Query

from framework.common.contracts import SnowflakeIdStr
from framework.common.exception import ServiceException
from framework.common.page import PageResult
from framework.common.schemas.request import IdReqVO, UpdateStatusReqVO
from framework.common.utils import ConversionUtils
from framework.starter_di.public import DiDependency
from framework.starter_security.public import SecurityRealm
from framework.starter_web.public import Result, RoutePolicy
from module_member.controller.admin.profile.vo.member_profile_index_list_req_vo import (
    MemberProfileIndexListReqVO,
)
from module_member.controller.admin.profile.vo.member_profile_index_page_req_vo import (
    MemberProfileIndexPageReqVO,
)
from module_member.controller.admin.profile.vo.member_profile_index_resp_vo import (
    MemberProfileIndexRespVO,
)
from module_member.controller.admin.profile.vo.member_profile_index_save_req_vo import (
    MemberProfileIndexSaveReqVO,
)
from module_member.definitions.constants.error_code_constants import ErrorCodeConstants
from module_member.service.profile.member_profile_index_service import MemberProfileIndexService

member_profile_index_controller = APIRouter(prefix="/profile-index", tags=["Member - 会员画像指标"])


class MemberProfileIndexController:
    @staticmethod
    @member_profile_index_controller.post("/create", summary="创建画像指标")
    @RoutePolicy(
        permissions=("member:profile-index:create",),
        realm=SecurityRealm.ACCOUNT,
    )
    async def create_profile_index(
        create_req_vo: MemberProfileIndexSaveReqVO,
        profile_index_service: MemberProfileIndexService = Depends(
            DiDependency(MemberProfileIndexService)
        ),
    ) -> Result[SnowflakeIdStr]:
        profile_index_id = await profile_index_service.create_profile_index(create_req_vo)
        return Result.success(data=profile_index_id)

    @staticmethod
    @member_profile_index_controller.put("/update", summary="更新画像指标")
    @RoutePolicy(
        permissions=("member:profile-index:update",),
        realm=SecurityRealm.ACCOUNT,
    )
    async def update_profile_index(
        update_req_vo: MemberProfileIndexSaveReqVO,
        profile_index_service: MemberProfileIndexService = Depends(
            DiDependency(MemberProfileIndexService)
        ),
    ) -> Result[bool]:
        await profile_index_service.update_profile_index(update_req_vo)
        return Result.success(data=True)

    @staticmethod
    @member_profile_index_controller.put("/update-status", summary="更新画像指标状态")
    @RoutePolicy(
        permissions=("member:profile-index:update",),
        realm=SecurityRealm.ACCOUNT,
    )
    async def update_profile_index_status(
        req_vo: UpdateStatusReqVO,
        profile_index_service: MemberProfileIndexService = Depends(
            DiDependency(MemberProfileIndexService)
        ),
    ) -> Result[bool]:
        await profile_index_service.update_profile_index_status(req_vo.id, req_vo.status)
        return Result.success(data=True)

    @staticmethod
    @member_profile_index_controller.delete("/delete", summary="删除画像指标")
    @RoutePolicy(
        permissions=("member:profile-index:delete",),
        realm=SecurityRealm.ACCOUNT,
    )
    async def delete_profile_index(
        req_vo: IdReqVO = Query(),
        profile_index_service: MemberProfileIndexService = Depends(
            DiDependency(MemberProfileIndexService)
        ),
    ) -> Result[bool]:
        await profile_index_service.delete_profile_index(req_vo.id)
        return Result.success(data=True)

    @staticmethod
    @member_profile_index_controller.get("/get", summary="获得画像指标详情")
    @RoutePolicy(
        permissions=("member:profile-index:query",),
        realm=SecurityRealm.ACCOUNT,
    )
    async def get_profile_index(
        req_vo: IdReqVO = Query(),
        profile_index_service: MemberProfileIndexService = Depends(
            DiDependency(MemberProfileIndexService)
        ),
    ) -> Result[MemberProfileIndexRespVO]:
        profile_index = await profile_index_service.get_profile_index(req_vo.id)
        if profile_index is None:
            raise ServiceException(ErrorCodeConstants.PROFILE_INDEX_NOT_EXISTS)
        return Result.success(data=MemberProfileIndexRespVO.model_validate(profile_index))

    @staticmethod
    @member_profile_index_controller.get("/list", summary="获得画像指标列表")
    @RoutePolicy(
        permissions=("member:profile-index:query",),
        realm=SecurityRealm.ACCOUNT,
    )
    async def get_profile_index_list(
        req_vo: MemberProfileIndexListReqVO = Query(),
        profile_index_service: MemberProfileIndexService = Depends(
            DiDependency(MemberProfileIndexService)
        ),
    ) -> Result[list[MemberProfileIndexRespVO]]:
        items = await profile_index_service.get_profile_index_list(req_vo.ids)
        return Result.success(data=ConversionUtils.list_to_vo_list(items, MemberProfileIndexRespVO))

    @staticmethod
    @member_profile_index_controller.get("/page", summary="获得画像指标分页列表")
    @RoutePolicy(
        permissions=("member:profile-index:query",),
        realm=SecurityRealm.ACCOUNT,
    )
    async def get_profile_index_page(
        page_req_vo: MemberProfileIndexPageReqVO = Query(),
        profile_index_service: MemberProfileIndexService = Depends(
            DiDependency(MemberProfileIndexService)
        ),
    ) -> Result[PageResult[MemberProfileIndexRespVO]]:
        page_result = await profile_index_service.get_profile_index_page(page_req_vo)
        return Result.success(data=page_result.convert(MemberProfileIndexRespVO))
