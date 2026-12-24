from __future__ import annotations

from collections.abc import Collection
from datetime import UTC, date, datetime, timedelta
from typing import override

from framework.common.dates import DateUtils
from framework.common.enums import StatusEnum
from framework.common.exception import ServiceException
from framework.common.page import PageQuery, PageResult
from framework.starter_database.public import (
    DatabaseErrorCodes,
    DatabaseException,
    transactional,
)
from framework.starter_di.public import Inject, service
from module_member.controller.admin.signin.vo.record.member_sign_in_record_page_req_vo import (
    MemberSignInRecordPageReqVO,
)
from module_member.controller.app.signin.vo.record.app_member_sign_in_record_summary_resp_vo import (
    AppMemberSignInRecordSummaryRespVO,
)
from module_member.dal.dataobject.signin.member_sign_in_record_do import MemberSignInRecordDO
from module_member.dal.mapper.signin.member_sign_in_record_mapper import MemberSignInRecordMapper
from module_member.dal.mapper.user.member_user_mapper import MemberUserMapper
from module_member.definitions.constants.error_code_constants import ErrorCodeConstants
from module_member.definitions.enums.level.member_experience_biz_type_enum import (
    MemberExperienceBizTypeEnum,
)
from module_member.definitions.enums.point.member_point_biz_type_enum import (
    MemberPointBizTypeEnum,
)
from module_member.service.level.member_level_service import MemberLevelService
from module_member.service.point.member_point_record_service import MemberPointRecordService
from module_member.service.signin.member_sign_in_config_service import MemberSignInConfigService
from module_member.service.signin.member_sign_in_record_service import MemberSignInRecordService


@service(interface=MemberSignInRecordService)
class MemberSignInRecordServiceImpl(MemberSignInRecordService):
    """会员签到记录服务实现，按框架日期工具本地时区落 sign_date 防并发重签。"""

    member_sign_in_record_mapper: MemberSignInRecordMapper = Inject()
    member_sign_in_config_service: MemberSignInConfigService = Inject()
    member_point_record_service: MemberPointRecordService = Inject()
    member_level_service: MemberLevelService = Inject()
    member_user_mapper: MemberUserMapper = Inject()
    date_utils: DateUtils = Inject()

    def _resolve_local_date(self, now: datetime | None) -> date:
        """将输入时刻按框架日期工具配置的本地时区转换为日历日期。"""
        if now is None:
            return self.date_utils.now().date()
        now_utc = now.replace(tzinfo=UTC) if now.tzinfo is None else now.astimezone(UTC)
        return self.date_utils.to_timezone(now_utc).date()

    @override
    async def get_sign_in_record_summary(
        self, user_id: int, *, now: datetime | None = None
    ) -> AppMemberSignInRecordSummaryRespVO:
        """按本地日历日统计总签到天数、当前连续天数与今日是否已签到。"""
        sign_count = await self.member_sign_in_record_mapper.select_count_by_user_id(user_id)
        if sign_count == 0:
            return AppMemberSignInRecordSummaryRespVO(
                total_day=0, continuous_day=0, today_sign_in=False
            )

        today = self._resolve_local_date(now)
        today_record = await self.member_sign_in_record_mapper.select_by_user_id_and_sign_date(
            user_id, today
        )
        if today_record is not None:
            return AppMemberSignInRecordSummaryRespVO(
                total_day=sign_count, continuous_day=today_record.day, today_sign_in=True
            )

        yesterday = today - timedelta(days=1)
        yesterday_record = await self.member_sign_in_record_mapper.select_by_user_id_and_sign_date(
            user_id, yesterday
        )
        continuous_day = yesterday_record.day if yesterday_record is not None else 0
        return AppMemberSignInRecordSummaryRespVO(
            total_day=sign_count, continuous_day=continuous_day, today_sign_in=False
        )

    @override
    async def get_sign_in_record_page(
        self, page_req_vo: MemberSignInRecordPageReqVO
    ) -> PageResult[MemberSignInRecordDO]:
        """后台分页查询会员签到记录，昵称条件先解析匹配会员编号。"""
        user_ids: set[int] | None = None
        if page_req_vo.nickname:
            users = await self.member_user_mapper.select_list_by_nickname_like(page_req_vo.nickname)
            if not users:
                return PageResult.empty()
            user_ids = {user.id for user in users}
        return await self.member_sign_in_record_mapper.select_page_by_admin(page_req_vo, user_ids)

    @override
    async def get_user_sign_record_page(
        self, user_id: int, page_query: PageQuery
    ) -> PageResult[MemberSignInRecordDO]:
        """App 端分页查询指定会员本人的签到记录。"""
        return await self.member_sign_in_record_mapper.select_page_by_user_id(user_id, page_query)

    @override
    @transactional
    async def create_sign_record(
        self, user_id: int, *, now: datetime | None = None
    ) -> MemberSignInRecordDO:
        """同事务执行防并发签到、发放积分、增加经验并触发等级重算。"""
        user = await self.member_user_mapper.select_by_id_for_update(user_id)
        if user is None:
            raise ServiceException(ErrorCodeConstants.USER_NOT_EXISTS)

        today = self._resolve_local_date(now)
        today_record = await self.member_sign_in_record_mapper.select_by_user_id_and_sign_date(
            user_id, today
        )
        if today_record is not None:
            raise ServiceException(ErrorCodeConstants.SIGN_IN_RECORD_TODAY_EXISTS)

        yesterday = today - timedelta(days=1)
        yesterday_record = await self.member_sign_in_record_mapper.select_by_user_id_and_sign_date(
            user_id, yesterday
        )
        continuous_day = yesterday_record.day + 1 if yesterday_record is not None else 1

        configs = await self.member_sign_in_config_service.get_sign_in_config_list(
            StatusEnum.ENABLE.code
        )
        if not configs:
            raise ServiceException(ErrorCodeConstants.SIGN_IN_CONFIG_NOT_EXISTS)

        cycle_days = configs[-1].day
        reward_day = ((continuous_day - 1) % cycle_days) + 1
        matched = next((item for item in configs if item.day == reward_day), None)
        if matched is None:
            raise ServiceException(ErrorCodeConstants.SIGN_IN_CONFIG_NOT_EXISTS)

        point = matched.point
        experience = matched.experience

        record = MemberSignInRecordDO(
            user_id=user_id,
            day=continuous_day,
            point=point,
            experience=experience,
            sign_date=today,
        )
        try:
            await self.member_sign_in_record_mapper.insert(record)
        except DatabaseException as error:
            if error.error_code is DatabaseErrorCodes.UNIQUE_VIOLATION:
                raise ServiceException(ErrorCodeConstants.SIGN_IN_RECORD_TODAY_EXISTS) from None
            raise

        if record.point > 0:
            await self.member_point_record_service.create_point_record(
                user_id, record.point, MemberPointBizTypeEnum.SIGN, str(record.id), now=now
            )

        if record.experience > 0:
            await self.member_level_service.add_experience(
                user_id, record.experience, MemberExperienceBizTypeEnum.SIGN_IN, str(record.id)
            )

        return record

    @override
    async def get_user_nickname_map(self, user_ids: Collection[int]) -> dict[int, str | None]:
        """批量查询会员编号对应的昵称映射。"""
        users = await self.member_user_mapper.select_by_ids(user_ids)
        return {user.id: user.nickname for user in users}
