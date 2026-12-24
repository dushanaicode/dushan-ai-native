from __future__ import annotations

from collections.abc import Mapping, Sequence

from framework.common.exception import GlobalErrorCodeConstants, ServiceException
from framework.common.page import PageResult
from module_member.controller.admin.user.vo.member_user_resp_vo import MemberUserRespVO
from module_member.controller.app.user.vo.app_member_user_info_resp_vo import (
    AppMemberUserInfoRespVO,
)
from module_member.controller.app.user.vo.app_member_user_level_resp_vo import (
    AppMemberUserLevelRespVO,
)
from module_member.dal.dataobject.group.member_group_do import MemberGroupDO
from module_member.dal.dataobject.tag.member_tag_do import MemberTagDO
from module_member.dal.dataobject.user.member_user_do import MemberUserDO


class MemberUserConvert:
    """会员用户 DO 与管理后台 / App 端响应 VO 之间的无状态转换器。"""

    @staticmethod
    def to_admin_resp(
        user: MemberUserDO,
        *,
        group_name: str | None = None,
        tag_names: Sequence[str] = (),
        area_name: str | None = None,
        level_name: str | None = None,
    ) -> MemberUserRespVO:
        """将单个会员 DO 与预取的关联名称组装为后台详情响应 VO。"""
        return MemberUserRespVO(
            id=user.id,
            username=user.username,
            mobile=user.mobile,
            email=user.email,
            status=user.status,
            nickname=user.nickname,
            avatar=user.avatar,
            name=user.name,
            sex=user.sex,
            birthday=user.birthday.date() if user.birthday is not None else None,
            area_id=user.area_id,
            area_name=area_name,
            mark=user.mark,
            point=user.point,
            experience=user.experience,
            tag_ids=list(user.tag_ids),
            tag_names=list(tag_names),
            level_id=user.level_id,
            level_name=level_name,
            group_id=user.group_id,
            group_name=group_name,
            register_ip=user.register_ip,
            register_terminal=user.register_terminal,
            login_ip=user.login_ip,
            login_date=user.login_date,
            create_time=user.create_time,
        )

    @staticmethod
    def to_admin_resp_page(
        page: PageResult[MemberUserDO],
        *,
        group_map: Mapping[int, MemberGroupDO],
        tag_map: Mapping[int, MemberTagDO],
        area_name_map: Mapping[int, str | None],
        level_name_map: Mapping[int, str] | None = None,
    ) -> PageResult[MemberUserRespVO]:
        """批量将分页会员 DO 转换为带关联名称的后台响应分页。"""
        items: list[MemberUserRespVO] = []
        for user in page.items:
            group_name: str | None = None
            if user.group_id is not None:
                if user.group_id not in group_map:
                    raise ServiceException(
                        GlobalErrorCodeConstants.CONFLICT,
                        msg=f"会员 {user.id} 关联的分组 {user.group_id} 不存在或已删除",
                    )
                group_name = group_map[user.group_id].name

            tag_names: list[str] = []
            for raw_id in user.tag_ids:
                tag_id = int(raw_id)
                if tag_id not in tag_map:
                    raise ServiceException(
                        GlobalErrorCodeConstants.CONFLICT,
                        msg=f"会员 {user.id} 关联的标签 {tag_id} 不存在或已删除",
                    )
                tag_names.append(tag_map[tag_id].name)

            area_name = area_name_map.get(user.area_id) if user.area_id is not None else None

            level_name: str | None = None
            if user.level_id is not None:
                if level_name_map is None or user.level_id not in level_name_map:
                    raise ServiceException(
                        GlobalErrorCodeConstants.CONFLICT,
                        msg=f"会员 {user.id} 关联的等级 {user.level_id} 不存在或已删除",
                    )
                level_name = level_name_map[user.level_id]

            items.append(
                MemberUserConvert.to_admin_resp(
                    user,
                    group_name=group_name,
                    tag_names=tag_names,
                    area_name=area_name,
                    level_name=level_name,
                )
            )
        return PageResult(items=items, total=page.total)

    @staticmethod
    def to_app_user_info(
        user: MemberUserDO,
        *,
        level: AppMemberUserLevelRespVO | None = None,
    ) -> AppMemberUserInfoRespVO:
        """将会员 DO 转换为 App 端个人中心信息响应 VO，绝不包含密码字段。"""
        return AppMemberUserInfoRespVO(
            id=user.id,
            nickname=user.nickname,
            avatar=user.avatar,
            mobile=user.mobile,
            email=user.email,
            sex=user.sex,
            point=user.point,
            experience=user.experience,
            level=level,
        )
