from collections.abc import Collection, Sequence
from typing import override

from loguru import logger

from framework.common.enums import StatusEnum
from framework.common.exception import (
    GlobalErrorCodeConstants,
    IllegalArgumentException,
    ServiceException,
)
from framework.starter_cache.public import DistributedLock
from framework.starter_database.public import (
    DatabaseErrorCodes,
    DatabaseException,
    transactional,
)
from framework.starter_di.public import Inject, service
from module_infra.api.file.file_api import FileApi
from module_member.controller.admin.level.vo.level.member_level_list_req_vo import (
    MemberLevelListReqVO,
)
from module_member.controller.admin.level.vo.level.member_level_save_req_vo import (
    MemberLevelSaveReqVO,
)
from module_member.dal.dataobject.level.member_level_do import MemberLevelDO
from module_member.dal.dataobject.level.member_level_record_do import MemberLevelRecordDO
from module_member.dal.dataobject.user.member_user_do import MemberUserDO
from module_member.dal.mapper.level.member_level_mapper import MemberLevelMapper
from module_member.dal.mapper.user.member_user_mapper import MemberUserMapper
from module_member.definitions.constants.error_code_constants import ErrorCodeConstants
from module_member.definitions.enums.level.member_experience_biz_type_enum import (
    MemberExperienceBizTypeEnum,
)
from module_member.service.level.member_experience_record_service import (
    MemberExperienceRecordService,
)
from module_member.service.level.member_level_record_service import MemberLevelRecordService
from module_member.service.level.member_level_service import MemberLevelService
from module_member.service.segment.member_segment_service import MemberSegmentService

_MAX_INT32 = 2_147_483_647


@service(interface=MemberLevelService)
class MemberLevelServiceImpl(MemberLevelService):
    """会员等级服务实现。"""

    WRITE_FIELDS = frozenset(
        {
            "name",
            "level",
            "experience",
            "discount_percent",
            "icon",
            "background_url",
            "status",
        }
    )

    member_level_mapper: MemberLevelMapper = Inject()
    member_level_record_service: MemberLevelRecordService = Inject()
    member_experience_record_service: MemberExperienceRecordService = Inject()
    member_user_mapper: MemberUserMapper = Inject()
    member_segment_service: MemberSegmentService = Inject()
    file_api: FileApi = Inject()
    locks: DistributedLock = Inject()

    def _level_config_lock(self):
        return self.locks.with_lock(
            "member:level:config",
            lease_seconds=30,
            wait_seconds=5,
            critical_section_timeout_seconds=20,
        )

    @override
    async def create_level(self, create_req_vo: MemberLevelSaveReqVO) -> int:
        """校验图片素材、事务外串行持锁并基于锁定当前读校验单调递增后新增等级。"""
        await self._validate_level_images(
            icon=create_req_vo.icon,
            background_url=create_req_vo.background_url,
        )
        try:
            async with self._level_config_lock():
                return await self._create_level_tx(create_req_vo)
        except DatabaseException as error:
            if error.error_code is DatabaseErrorCodes.UNIQUE_VIOLATION:
                await self._raise_unique_conflict(
                    None, create_req_vo.name, create_req_vo.level, error
                )
            raise

    @transactional
    async def _create_level_tx(self, create_req_vo: MemberLevelSaveReqVO) -> int:
        locked_levels = await self.member_level_mapper.select_all_for_update()
        self._validate_config_valid(
            locked_levels, None, create_req_vo.name, create_req_vo.level, create_req_vo.experience
        )
        level_do = MemberLevelDO(
            **create_req_vo.to_write_dict(fields=self.WRITE_FIELDS, exclude_unset=False)
        )
        await self.member_level_mapper.insert(level_do)
        return level_do.id

    @override
    async def update_level(self, update_req_vo: MemberLevelSaveReqVO) -> None:
        """校验存在、图片素材、事务外串行持锁并基于锁定当前读校验配置合法后更新等级。"""
        if update_req_vo.id is None:
            raise ServiceException(ErrorCodeConstants.LEVEL_NOT_EXISTS)
        level_id = update_req_vo.id
        values = update_req_vo.to_write_dict(fields=self.WRITE_FIELDS, exclude_unset=True)
        await self._validate_level_images(
            icon=values["icon"] if "icon" in values else None,
            background_url=values["background_url"] if "background_url" in values else None,
        )
        try:
            async with self._level_config_lock():
                await self._update_level_tx(level_id, update_req_vo, values)
        except DatabaseException as error:
            if error.error_code is DatabaseErrorCodes.UNIQUE_VIOLATION:
                await self._raise_unique_conflict(
                    level_id, update_req_vo.name, update_req_vo.level, error
                )
            raise

    @transactional
    async def _update_level_tx(
        self, level_id: int, update_req_vo: MemberLevelSaveReqVO, values: dict[str, object]
    ) -> None:
        locked_levels = await self.member_level_mapper.select_all_for_update()
        if all(item.id != level_id for item in locked_levels):
            raise ServiceException(ErrorCodeConstants.LEVEL_NOT_EXISTS)
        self._validate_config_valid(
            locked_levels,
            level_id,
            update_req_vo.name,
            update_req_vo.level,
            update_req_vo.experience,
        )
        await self.member_level_mapper.update_by_id(MemberLevelDO(id=level_id, **values))

    @override
    @transactional
    async def update_level_status(self, level_id: int, status: int) -> None:
        """锁定会员等级并仅更新其启用状态。"""
        self._validate_positive_int(level_id, "会员等级编号必须为正整数")
        self._validate_status_code(status)
        level_do = await self.member_level_mapper.select_by_id_for_update(level_id)
        if level_do is None:
            raise ServiceException(ErrorCodeConstants.LEVEL_NOT_EXISTS)
        if level_do.status == status:
            return
        await self.member_level_mapper.update_by_id(MemberLevelDO(id=level_id, status=status))

    @override
    @transactional
    async def delete_level(self, level_id: int) -> None:
        """锁定等级并校验无归属会员后软删除等级。"""
        level_do = await self.member_level_mapper.select_by_id_for_update(level_id)
        if level_do is None:
            raise ServiceException(ErrorCodeConstants.LEVEL_NOT_EXISTS)
        await self._validate_level_has_user(level_id)
        await self.member_level_mapper.delete_by_id(level_id)

    @override
    async def get_level(self, level_id: int) -> MemberLevelDO | None:
        """按编号查询会员等级。"""
        return await self.member_level_mapper.select_by_id(level_id)

    @override
    async def get_level_list(self, ids: Collection[int]) -> list[MemberLevelDO]:
        """按编号集合批量查询会员等级。"""
        return await self.member_level_mapper.select_by_ids(ids)

    @override
    async def get_level_list_by_vo(self, list_req_vo: MemberLevelListReqVO) -> list[MemberLevelDO]:
        """按条件查询会员等级列表。"""
        return await self.member_level_mapper.select_list_by_vo(list_req_vo)

    @override
    async def get_enable_level_list(self) -> list[MemberLevelDO]:
        """查询启用状态的会员等级列表（按等级序号升序）。"""
        return await self.member_level_mapper.select_list_by_status(StatusEnum.ENABLE.code)

    @override
    @transactional
    async def update_user_level(self, user_id: int, level_id: int | None, reason: str) -> None:
        """管理员调整或取消会员等级，取消时 level_id 落库为 None。"""
        user = await self.member_user_mapper.select_by_id_for_update(user_id)
        if user is None:
            raise ServiceException(ErrorCodeConstants.USER_NOT_EXISTS)
        if level_id is None:
            if user.level_id is None:
                return
            level_record = MemberLevelRecordDO(
                user_id=user.id,
                level_id=None,
                level=0,
                discount_percent=100,
                experience=-user.experience,
                user_experience=0,
                remark=reason,
                description="管理员取消了等级",
            )
        else:
            member_level = await self.member_level_mapper.select_by_id_for_update(level_id)
            if member_level is None:
                raise ServiceException(ErrorCodeConstants.LEVEL_NOT_EXISTS)
            if member_level.status != StatusEnum.ENABLE.code:
                raise ServiceException(
                    GlobalErrorCodeConstants.CONFLICT,
                    msg="会员等级已禁用，无法分配给会员",
                    message_key="member.level.disabled",
                )
            if user.level_id == level_id:
                return
            level_record = MemberLevelRecordDO(
                user_id=user.id,
                level_id=member_level.id,
                level=member_level.level,
                discount_percent=member_level.discount_percent,
                experience=member_level.experience - user.experience,
                user_experience=member_level.experience,
                remark=reason,
                description=f"管理员调整为：{member_level.name}",
            )

        record_id = await self.member_level_record_service.create_level_record(level_record)
        if level_record.experience != 0:
            await self.member_experience_record_service.create_experience_record(
                user.id,
                level_record.experience,
                level_record.user_experience,
                MemberExperienceBizTypeEnum.ADMIN,
                str(record_id),
            )
        await self.member_user_mapper.update_by_id(
            MemberUserDO(
                id=user.id,
                level_id=level_id,
                experience=level_record.user_experience,
            )
        )
        await self.member_segment_service.invalidate_segments_by_fields(("level_id", "experience"))

    @staticmethod
    def _validate_experience_change_input(
        experience: int, biz_type: MemberExperienceBizTypeEnum, biz_id: str
    ) -> str:
        """校验经验变动额、业务编号与业务类型方向一致，禁止零变动和隐式翻转符号。"""
        if isinstance(experience, bool) or not isinstance(experience, int):
            raise IllegalArgumentException(msg="变动经验必须为整数")
        if experience == 0:
            raise IllegalArgumentException(msg="变动经验不能为 0")
        if abs(experience) > _MAX_INT32:
            raise IllegalArgumentException(msg="变动经验超出允许范围")
        if not isinstance(biz_id, str) or not biz_id.strip():
            raise IllegalArgumentException(msg="经验业务编号不能为空")
        normalized_biz_id = biz_id.strip()
        if len(normalized_biz_id) > 64:
            raise IllegalArgumentException(msg="经验业务编号长度不能超过 64")
        if biz_type is not MemberExperienceBizTypeEnum.ADMIN:
            if biz_type.is_add and experience < 0:
                raise IllegalArgumentException(msg=f"业务类型 {biz_type.label} 仅支持增加经验")
            if not biz_type.is_add and experience > 0:
                raise IllegalArgumentException(msg=f"业务类型 {biz_type.label} 仅支持扣减经验")
        return normalized_biz_id

    @override
    async def add_experience(
        self,
        user_id: int,
        experience: int,
        biz_type: MemberExperienceBizTypeEnum,
        biz_id: str,
    ) -> None:
        """增减会员经验并在同一事务内按业务键幂等防重与重算会员等级。"""
        normalized_biz_id = self._validate_experience_change_input(experience, biz_type, biz_id)
        try:
            await self._add_experience_tx(user_id, experience, biz_type, normalized_biz_id)
        except DatabaseException as error:
            if error.error_code is DatabaseErrorCodes.UNIQUE_VIOLATION:
                existing = (
                    await self.member_experience_record_service.get_experience_record_by_biz_key(
                        user_id, biz_type, normalized_biz_id
                    )
                )
                if existing is None:
                    raise
                if existing.experience != experience:
                    raise ServiceException(
                        GlobalErrorCodeConstants.CONFLICT,
                        biz_type.code,
                        normalized_biz_id,
                        existing.experience,
                        experience,
                        msg="经验业务键冲突：biz_type={} biz_id={} 原变动 {} 与本次 {} 不一致",
                        message_key="member.experience.reference_conflict",
                    ) from error
                logger.info(
                    "经验变动幂等防重拦截 user_id={} biz_type={} biz_id={} experience={}",
                    user_id,
                    biz_type.code,
                    normalized_biz_id,
                    experience,
                )
                return
            raise

    @transactional
    async def _add_experience_tx(
        self,
        user_id: int,
        experience: int,
        biz_type: MemberExperienceBizTypeEnum,
        biz_id: str,
    ) -> None:
        user = await self.member_user_mapper.select_by_id_for_update(user_id)
        if user is None:
            raise ServiceException(ErrorCodeConstants.USER_NOT_EXISTS)

        existing = await self.member_experience_record_service.get_experience_record_by_biz_key(
            user.id, biz_type, biz_id
        )
        if existing is not None:
            if existing.experience == experience:
                return
            raise ServiceException(
                GlobalErrorCodeConstants.CONFLICT,
                biz_type.code,
                biz_id,
                existing.experience,
                experience,
                msg="经验业务键冲突：biz_type={} biz_id={} 原变动 {} 与本次 {} 不一致",
                message_key="member.experience.reference_conflict",
            )

        new_experience = user.experience + experience
        if new_experience < 0:
            raise ServiceException(
                GlobalErrorCodeConstants.CONFLICT,
                msg=f"会员经验不足：当前 {user.experience}，无法扣减 {-experience}",
            )
        if new_experience > _MAX_INT32:
            raise IllegalArgumentException(
                msg="会员总经验超出允许范围", message_key="member.experience.total_out_of_range"
            )

        await self.member_experience_record_service.create_experience_record(
            user.id, experience, new_experience, biz_type, biz_id
        )
        await self._apply_recalculated_level(user, new_experience, is_increase=experience > 0)

    @override
    @transactional
    async def calculate_new_level(self, user_id: int, experience: int) -> None:
        """按非负目标经验值重算并同步更新会员等级。"""
        if isinstance(experience, bool) or not isinstance(experience, int) or experience < 0:
            raise IllegalArgumentException(msg="目标经验必须为非负整数")
        if experience > _MAX_INT32:
            raise IllegalArgumentException(msg="目标经验超出允许范围")
        user = await self.member_user_mapper.select_by_id_for_update(user_id)
        if user is None:
            raise ServiceException(ErrorCodeConstants.USER_NOT_EXISTS)
        await self._apply_recalculated_level(
            user, experience, is_increase=experience >= user.experience
        )

    async def _apply_recalculated_level(
        self, user: MemberUserDO, new_experience: int, *, is_increase: bool
    ) -> None:
        """在当前事务内按最新经验解析目标等级；变更到非空等级前锁定当前等级表复核有效，跌破最低阈值清除等级。"""
        target_level = await self._resolve_target_level(new_experience)
        if target_level is not None and target_level.id != user.level_id:
            locked_levels = await self.member_level_mapper.select_all_for_update()
            target_level = self._resolve_target_level_from_list(locked_levels, new_experience)
        target_level_id = None if target_level is None else target_level.id

        if target_level_id == user.level_id:
            await self.member_user_mapper.update_by_id(
                MemberUserDO(id=user.id, experience=new_experience)
            )
            await self.member_segment_service.invalidate_segments_by_fields(("experience",))
            return

        if target_level is None:
            level_record = MemberLevelRecordDO(
                user_id=user.id,
                level_id=None,
                level=0,
                discount_percent=100,
                experience=0,
                user_experience=new_experience,
                remark=None,
                description="经验不足，取消等级",
            )
        else:
            verb = "升级为" if is_increase else "调整为"
            level_record = MemberLevelRecordDO(
                user_id=user.id,
                level_id=target_level.id,
                level=target_level.level,
                discount_percent=target_level.discount_percent,
                experience=target_level.experience,
                user_experience=new_experience,
                remark=None,
                description=f"{verb}：{target_level.name}",
            )
        await self.member_level_record_service.create_level_record(level_record)
        await self.member_user_mapper.update_by_id(
            MemberUserDO(id=user.id, level_id=target_level_id, experience=new_experience)
        )
        await self.member_segment_service.invalidate_segments_by_fields(("level_id", "experience"))

    async def _resolve_target_level(self, user_experience: int) -> MemberLevelDO | None:
        """按启用等级解析真实目标等级；无满足阈值返回 None，等级阈值矛盾时报错。"""
        levels = await self.get_enable_level_list()
        return self._resolve_target_level_from_list(levels, user_experience)

    @staticmethod
    def _resolve_target_level_from_list(
        levels: Sequence[MemberLevelDO], user_experience: int
    ) -> MemberLevelDO | None:
        """基于给定等级集合筛选启用等级、校验单调递增并返回最高达标等级。"""
        enabled_levels = sorted(
            (item for item in levels if item.status == StatusEnum.ENABLE.code),
            key=lambda item: (item.level, item.id),
        )
        if not enabled_levels:
            return None
        prev_level: MemberLevelDO | None = None
        for item in enabled_levels:
            if prev_level is not None and (
                item.level <= prev_level.level or item.experience <= prev_level.experience
            ):
                raise ServiceException(
                    GlobalErrorCodeConstants.CONFLICT,
                    prev_level.level,
                    prev_level.experience,
                    item.level,
                    item.experience,
                    msg="会员等级配置存在冲突：等级 {}({}) 与 {}({})",
                    message_key="member.level.threshold_conflict",
                )
            prev_level = item
        eligible = [item for item in enabled_levels if user_experience >= item.experience]
        if not eligible:
            return None
        return eligible[-1]

    async def _validate_level_images(
        self, *, icon: object | None, background_url: object | None
    ) -> None:
        if isinstance(icon, str) and not await self.file_api.is_public_image_url(icon):
            raise IllegalArgumentException(
                msg="等级图标必须是本系统已登记的公开图片", message_key="member.level.invalid_icon"
            )
        if isinstance(background_url, str) and not await self.file_api.is_public_image_url(
            background_url
        ):
            raise IllegalArgumentException(
                msg="等级背景图必须是本系统已登记的公开图片",
                message_key="member.level.invalid_background",
            )

    async def _raise_unique_conflict(
        self, level_id: int | None, name: str, level: int, error: DatabaseException
    ) -> None:
        existing_name = await self.member_level_mapper.select_by_name(name)
        if existing_name is not None and existing_name.id != level_id:
            raise ServiceException(
                ErrorCodeConstants.LEVEL_NAME_EXISTS, existing_name.name
            ) from error
        existing_level = await self.member_level_mapper.select_by_level(level)
        if existing_level is not None and existing_level.id != level_id:
            raise ServiceException(
                ErrorCodeConstants.LEVEL_VALUE_EXISTS, existing_level.level, existing_level.name
            ) from error
        raise error

    @staticmethod
    def _validate_positive_int(value: object, message: str) -> None:
        if isinstance(value, bool) or not isinstance(value, int) or value <= 0:
            raise IllegalArgumentException(msg=message)

    @staticmethod
    def _validate_status_code(status: object) -> None:
        if isinstance(status, bool) or not isinstance(status, int):
            raise IllegalArgumentException(msg="会员等级状态必须为整数")
        if StatusEnum.get_by_code(status) is None:
            raise IllegalArgumentException(msg="会员等级状态不在允许范围内")

    async def _validate_level_has_user(self, level_id: int) -> None:
        count = await self.member_user_mapper.select_count_by_level_id(level_id)
        if count > 0:
            raise ServiceException(ErrorCodeConstants.LEVEL_HAS_USER)

    @staticmethod
    def _validate_config_valid(
        locked_levels: Sequence[MemberLevelDO],
        level_id: int | None,
        name: str,
        level: int,
        experience: int,
    ) -> None:
        ordered_levels = sorted(locked_levels, key=lambda item: (item.level, item.id))
        for existing in ordered_levels:
            if level_id is not None and existing.id == level_id:
                continue
            if existing.name == name:
                raise ServiceException(ErrorCodeConstants.LEVEL_NAME_EXISTS, existing.name)
            if existing.level == level:
                raise ServiceException(
                    ErrorCodeConstants.LEVEL_VALUE_EXISTS, existing.level, existing.name
                )
            if existing.level < level and experience <= existing.experience:
                raise ServiceException(
                    ErrorCodeConstants.LEVEL_EXPERIENCE_MIN, existing.name, existing.experience
                )
            if existing.level > level and experience >= existing.experience:
                raise ServiceException(
                    ErrorCodeConstants.LEVEL_EXPERIENCE_MAX, existing.name, existing.experience
                )
