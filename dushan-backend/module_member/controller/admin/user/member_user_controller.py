from fastapi import APIRouter, Depends, Query

from framework.common.enums import UserTypeEnum
from framework.common.exception import (
    GlobalErrorCodeConstants,
    IllegalArgumentException,
    ServiceException,
)
from framework.common.page import PageResult
from framework.common.schemas.request import IdListReqVO, IdReqVO
from framework.starter_di.public import DiDependency
from framework.starter_ip.public import AreaService, IpSettings
from framework.starter_security.public import SecurityContext, SecurityRealm
from framework.starter_web.public import AccessLogPolicy, Result, RoutePolicy
from module_member.controller.admin.user.vo.member_user_credentials_resp_vo import (
    MemberUserCredentialsRespVO,
    MemberUserIdentityRespVO,
)
from module_member.controller.admin.user.vo.member_user_force_logout_req_vo import (
    MemberUserForceLogoutReqVO,
)
from module_member.controller.admin.user.vo.member_user_online_device_resp_vo import (
    MemberUserOnlineDeviceRespVO,
)
from module_member.controller.admin.user.vo.member_user_page_req_vo import MemberUserPageReqVO
from module_member.controller.admin.user.vo.member_user_point_adjustment_query_req_vo import (
    MemberUserPointAdjustmentQueryReqVO,
)
from module_member.controller.admin.user.vo.member_user_point_adjustment_resp_vo import (
    MemberUserPointAdjustmentRespVO,
)
from module_member.controller.admin.user.vo.member_user_resp_vo import MemberUserRespVO
from module_member.controller.admin.user.vo.member_user_simple_page_req_vo import (
    MemberUserSimplePageReqVO,
)
from module_member.controller.admin.user.vo.member_user_simple_resp_vo import (
    MemberUserSimpleRespVO,
)
from module_member.controller.admin.user.vo.member_user_update_level_req_vo import (
    MemberUserUpdateLevelReqVO,
)
from module_member.controller.admin.user.vo.member_user_update_point_req_vo import (
    MemberUserUpdatePointReqVO,
)
from module_member.controller.admin.user.vo.member_user_update_req_vo import MemberUserUpdateReqVO
from module_member.convert.user.member_user_convert import MemberUserConvert
from module_member.definitions.constants.error_code_constants import ErrorCodeConstants
from module_member.definitions.enums.identity.member_identity_type_enum import (
    MemberIdentityTypeEnum,
)
from module_member.service.group.member_group_service import MemberGroupService
from module_member.service.identity.member_identity_service import MemberIdentityService
from module_member.service.level.member_level_service import MemberLevelService
from module_member.service.point.member_point_record_service import MemberPointRecordService
from module_member.service.tag.member_tag_service import MemberTagService
from module_member.service.user.member_user_service import MemberUserService
from module_system.api.oauth2.oauth2_session_api import OAuth2SessionApi

member_user_controller = APIRouter(prefix="/user", tags=["Member - 会员用户"])


class MemberUserController:
    """管理后台 - 会员用户查询与基础档案管理控制器。"""

    _MAX_SIMPLE_LIST_IDS = 100

    @staticmethod
    @member_user_controller.get(
        "/simple-page",
        summary="获得会员用户精简分页",
        description="用于通知推送等跨模块场景按昵称模糊或完整手机号精确匹配分页选择启用会员，仅返回最小展示字段",
    )
    @RoutePolicy(
        permissions=("member:user:query", "system:notification:send"),
        permission_mode="any",
        realm=SecurityRealm.ACCOUNT,
    )
    @AccessLogPolicy(enabled=False)
    async def get_simple_user_page(
        req_vo: MemberUserSimplePageReqVO = Query(),
        user_service: MemberUserService = Depends(DiDependency(MemberUserService)),
    ) -> Result[PageResult[MemberUserSimpleRespVO]]:
        """分页查询会员精简信息，手机号按框架脱敏类型输出。"""
        page = await user_service.get_simple_user_page(req_vo)
        return Result.success(data=page.convert(MemberUserSimpleRespVO))

    @staticmethod
    @member_user_controller.get(
        "/simple-list-by-ids",
        summary="按编号批量获得会员精简信息",
        description="用于选择器已选会员回显，单次最多查询 100 个编号",
    )
    @RoutePolicy(
        permissions=("member:user:query", "system:notification:send"),
        permission_mode="any",
        realm=SecurityRealm.ACCOUNT,
    )
    @AccessLogPolicy(enabled=False)
    async def get_simple_user_list_by_ids(
        req_vo: IdListReqVO = Query(),
        user_service: MemberUserService = Depends(DiDependency(MemberUserService)),
    ) -> Result[list[MemberUserSimpleRespVO]]:
        """按编号集合批量回显会员精简信息。"""
        if len(req_vo.ids) > MemberUserController._MAX_SIMPLE_LIST_IDS:
            raise IllegalArgumentException(
                msg="单次最多查询 {} 个会员编号",
                message_key="member.user.query_limit",
                format_args=(MemberUserController._MAX_SIMPLE_LIST_IDS,),
            )
        users = await user_service.get_user_list(req_vo.ids)
        return Result.success(data=[MemberUserSimpleRespVO.model_validate(item) for item in users])

    @staticmethod
    @member_user_controller.get("/credentials", summary="获得会员登录凭证概览")
    @RoutePolicy(permissions=("member:user:query",), realm=SecurityRealm.ACCOUNT)
    @AccessLogPolicy(enabled=False)
    async def get_user_credentials(
        req_vo: IdReqVO = Query(),
        user_service: MemberUserService = Depends(DiDependency(MemberUserService)),
        identity_service: MemberIdentityService = Depends(DiDependency(MemberIdentityService)),
    ) -> Result[MemberUserCredentialsRespVO]:
        user = await user_service.get_user(req_vo.id)
        if user is None:
            raise ServiceException(ErrorCodeConstants.USER_NOT_EXISTS)
        identities = await identity_service.get_identity_list_by_user_id(user.id)
        return Result.success(
            data=MemberUserCredentialsRespVO(
                password_set=bool(user.password),
                identities=[
                    MemberUserIdentityRespVO(
                        identity_type=item.identity_type,
                        mobile=item.identifier
                        if item.identity_type == MemberIdentityTypeEnum.MOBILE.code
                        else None,
                        verified=item.verified,
                    )
                    for item in identities
                ],
            )
        )

    @staticmethod
    @member_user_controller.get("/online-devices", summary="获得会员在线设备")
    @RoutePolicy(permissions=("member:user:query",), realm=SecurityRealm.ACCOUNT)
    @AccessLogPolicy(enabled=False)
    async def get_online_devices(
        req_vo: IdReqVO = Query(),
        user_service: MemberUserService = Depends(DiDependency(MemberUserService)),
        sessions: OAuth2SessionApi = Depends(DiDependency(OAuth2SessionApi)),
    ) -> Result[list[MemberUserOnlineDeviceRespVO]]:
        user = await user_service.get_user(req_vo.id)
        if user is None:
            raise ServiceException(ErrorCodeConstants.USER_NOT_EXISTS)
        rows = await sessions.list_user_sessions(user.id, UserTypeEnum.MEMBER)
        return Result.success(
            data=[MemberUserOnlineDeviceRespVO.model_validate(row) for row in rows]
        )

    @staticmethod
    @member_user_controller.delete("/online-devices", summary="强制退出会员在线设备")
    @RoutePolicy(permissions=("member:user:update",), realm=SecurityRealm.ACCOUNT)
    async def force_logout(
        req_vo: MemberUserForceLogoutReqVO = Query(),
        user_service: MemberUserService = Depends(DiDependency(MemberUserService)),
        sessions: OAuth2SessionApi = Depends(DiDependency(OAuth2SessionApi)),
    ) -> Result[bool]:
        user = await user_service.get_user(req_vo.id)
        if user is None:
            raise ServiceException(ErrorCodeConstants.USER_NOT_EXISTS)
        await sessions.revoke_user_session(user.id, UserTypeEnum.MEMBER, req_vo.family_id)
        return Result.success(data=True)

    @staticmethod
    @member_user_controller.get("/page", summary="获得会员用户分页")
    @RoutePolicy(permissions=("member:user:query",), realm=SecurityRealm.ACCOUNT)
    async def get_user_page(
        req_vo: MemberUserPageReqVO = Query(),
        user_service: MemberUserService = Depends(DiDependency(MemberUserService)),
        group_service: MemberGroupService = Depends(DiDependency(MemberGroupService)),
        tag_service: MemberTagService = Depends(DiDependency(MemberTagService)),
        level_service: MemberLevelService = Depends(DiDependency(MemberLevelService)),
        area_service: AreaService = Depends(DiDependency(AreaService)),
        ip_settings: IpSettings = Depends(DiDependency(IpSettings)),
    ) -> Result[PageResult[MemberUserRespVO]]:
        """分页查询会员并批量回填分组、标签、等级与地区名称。"""
        page = await user_service.get_user_page(req_vo)
        if not page.items:
            return Result.success(data=PageResult.empty(total=page.total))
        group_ids = {user.group_id for user in page.items if user.group_id is not None}
        tag_ids = {int(raw_id) for user in page.items for raw_id in user.tag_ids}
        level_ids = {user.level_id for user in page.items if user.level_id is not None}
        area_ids = {user.area_id for user in page.items if user.area_id is not None}
        group_map = (
            {item.id: item for item in await group_service.get_group_list(group_ids)}
            if group_ids
            else {}
        )
        missing_group_ids = sorted(group_ids - set(group_map))
        if missing_group_ids:
            raise ServiceException(
                GlobalErrorCodeConstants.CONFLICT,
                missing_group_ids,
                msg="会员关联分组不存在：group_ids={}",
                message_key="member.user.groups_missing",
            )
        tag_map = (
            {item.id: item for item in await tag_service.get_tag_list(tag_ids)} if tag_ids else {}
        )
        missing_tag_ids = sorted(tag_ids - set(tag_map))
        if missing_tag_ids:
            raise ServiceException(
                GlobalErrorCodeConstants.CONFLICT,
                missing_tag_ids,
                msg="会员关联标签不存在：tag_ids={}",
                message_key="member.user.tags_missing",
            )
        level_name_map = (
            {item.id: item.name for item in await level_service.get_level_list(level_ids)}
            if level_ids
            else {}
        )
        missing_level_ids = sorted(level_ids - set(level_name_map))
        if missing_level_ids:
            raise ServiceException(
                GlobalErrorCodeConstants.CONFLICT,
                missing_level_ids,
                msg="会员关联等级不存在：level_ids={}",
                message_key="member.user.levels_missing",
            )
        area_name_map = (
            {area_id: area_service.format_area_path(area_id) for area_id in area_ids}
            if ip_settings.enabled and area_ids
            else {}
        )
        return Result.success(
            data=MemberUserConvert.to_admin_resp_page(
                page,
                group_map=group_map,
                tag_map=tag_map,
                area_name_map=area_name_map,
                level_name_map=level_name_map,
            )
        )

    @staticmethod
    @member_user_controller.get("/get", summary="获得会员用户详情")
    @RoutePolicy(permissions=("member:user:query",), realm=SecurityRealm.ACCOUNT)
    async def get_user(
        req_vo: IdReqVO = Query(),
        user_service: MemberUserService = Depends(DiDependency(MemberUserService)),
        group_service: MemberGroupService = Depends(DiDependency(MemberGroupService)),
        tag_service: MemberTagService = Depends(DiDependency(MemberTagService)),
        level_service: MemberLevelService = Depends(DiDependency(MemberLevelService)),
        area_service: AreaService = Depends(DiDependency(AreaService)),
        ip_settings: IpSettings = Depends(DiDependency(IpSettings)),
    ) -> Result[MemberUserRespVO]:
        """按编号查询会员详情并回填分组、标签、等级与地区名称，关联缺失时显式报错。"""
        user = await user_service.get_user(req_vo.id)
        if user is None:
            raise ServiceException(ErrorCodeConstants.USER_NOT_EXISTS)

        group_name: str | None = None
        if user.group_id is not None:
            group = await group_service.get_group(user.group_id)
            if group is None:
                raise ServiceException(
                    GlobalErrorCodeConstants.CONFLICT,
                    user.group_id,
                    msg="会员关联分组不存在：group_id={}",
                    message_key="member.user.group_missing",
                )
            group_name = group.name

        raw_tag_ids = [int(raw_id) for raw_id in user.tag_ids]
        tag_map = (
            {item.id: item for item in await tag_service.get_tag_list(raw_tag_ids)}
            if raw_tag_ids
            else {}
        )
        missing_tag_ids = [tid for tid in raw_tag_ids if tid not in tag_map]
        if missing_tag_ids:
            raise ServiceException(
                GlobalErrorCodeConstants.CONFLICT,
                missing_tag_ids,
                msg="会员关联标签不存在：tag_ids={}",
                message_key="member.user.tags_missing",
            )
        tag_names = [tag_map[tid].name for tid in raw_tag_ids]

        level_name: str | None = None
        if user.level_id is not None:
            level = await level_service.get_level(user.level_id)
            if level is None:
                raise ServiceException(
                    GlobalErrorCodeConstants.CONFLICT,
                    user.level_id,
                    msg="会员关联等级不存在：level_id={}",
                    message_key="member.user.level_missing",
                )
            level_name = level.name

        area_name = (
            area_service.format_area_path(user.area_id)
            if ip_settings.enabled and user.area_id is not None
            else None
        )
        return Result.success(
            data=MemberUserConvert.to_admin_resp(
                user,
                group_name=group_name,
                tag_names=tag_names,
                area_name=area_name,
                level_name=level_name,
            )
        )

    @staticmethod
    @member_user_controller.put("/update", summary="更新会员用户")
    @RoutePolicy(permissions=("member:user:update",), realm=SecurityRealm.ACCOUNT)
    async def update_user(
        req_vo: MemberUserUpdateReqVO,
        user_service: MemberUserService = Depends(DiDependency(MemberUserService)),
    ) -> Result[bool]:
        """按增量契约更新会员基础资料、分组、标签与启用状态（未传字段保持原值）。"""
        await user_service.update_user(req_vo)
        return Result.success(data=True)

    @staticmethod
    @member_user_controller.put("/update-level", summary="更新会员用户等级")
    @RoutePolicy(
        permissions=("member:user:update-level",),
        realm=SecurityRealm.ACCOUNT,
    )
    async def update_user_level(
        req_vo: MemberUserUpdateLevelReqVO,
        level_service: MemberLevelService = Depends(DiDependency(MemberLevelService)),
    ) -> Result[bool]:
        """调整或取消会员等级，同步更新经验并写入等级与经验变更记录。"""
        await level_service.update_user_level(req_vo.id, req_vo.level_id, req_vo.reason)
        return Result.success(data=True)

    @staticmethod
    @member_user_controller.put("/update-point", summary="更新会员用户积分")
    @RoutePolicy(
        permissions=("member:user:update-point",),
        realm=SecurityRealm.ACCOUNT,
    )
    async def update_user_point(
        req_vo: MemberUserUpdatePointReqVO,
        point_record_service: MemberPointRecordService = Depends(
            DiDependency(MemberPointRecordService)
        ),
        security: SecurityContext = Depends(DiDependency(SecurityContext)),
    ) -> Result[bool]:
        """由管理员按稳定业务键增减会员积分，服务端校验同键载荷一致性。"""
        operator_id = int(security.require().account_id)
        await point_record_service.create_admin_point_record(
            req_vo.id, req_vo.change_point, req_vo.biz_id, operator_id=operator_id
        )
        return Result.success(data=True)

    @staticmethod
    @member_user_controller.get("/point-adjustment", summary="核对管理员积分调账结果")
    @RoutePolicy(
        permissions=("member:user:update-point", "member:point-record:query"),
        permission_mode="any",
        realm=SecurityRealm.ACCOUNT,
    )
    async def get_admin_point_adjustment(
        req_vo: MemberUserPointAdjustmentQueryReqVO = Query(),
        point_record_service: MemberPointRecordService = Depends(
            DiDependency(MemberPointRecordService)
        ),
    ) -> Result[MemberUserPointAdjustmentRespVO]:
        """按会员编号与调账业务键从主库核对调账是否已落账，供回包丢失时查账。"""
        record = await point_record_service.get_admin_point_adjustment(
            req_vo.user_id, req_vo.biz_id
        )
        if record is None:
            return Result.success(
                data=MemberUserPointAdjustmentRespVO(settled=False, biz_id=req_vo.biz_id)
            )
        return Result.success(
            data=MemberUserPointAdjustmentRespVO(
                settled=True,
                biz_id=record.biz_id,
                record_id=record.id,
                user_id=record.user_id,
                action=record.action,
                point=record.point,
                total_point=record.total_point,
                create_time=record.create_time,
            )
        )
