import calendar
from datetime import UTC, date, datetime, timedelta
from typing import override

from framework.common.exception import (
    GlobalErrorCodeConstants,
    IllegalArgumentException,
    ServiceException,
)
from framework.starter_database.public import (
    DatabaseErrorCodes,
    DatabaseException,
    transactional,
)
from framework.starter_di.public import Inject, service
from module_member.controller.admin.config.vo.member_config_save_req_vo import (
    MemberConfigSaveReqVO,
)
from module_member.dal.dataobject.config.member_config_do import MemberConfigDO
from module_member.dal.mapper.config.member_config_mapper import MemberConfigMapper
from module_member.definitions.enums.config.member_point_expire_type_enum import (
    MemberPointExpireTypeEnum,
)
from module_member.service.config.member_config_service import MemberConfigService

_MAX_INT32 = 2_147_483_647


@service(interface=MemberConfigService)
class MemberConfigServiceImpl(MemberConfigService):
    """会员配置服务实现。"""

    WRITE_FIELDS = frozenset(
        {
            "point_trade_deduct_enable",
            "point_trade_deduct_unit_price",
            "point_trade_deduct_max_price",
            "point_trade_give_point",
            "point_expire_type",
            "point_expire_value",
            "deletion_retention_days",
        }
    )

    member_config_mapper: MemberConfigMapper = Inject()

    @override
    async def save_config(
        self, save_req_vo: MemberConfigSaveReqVO, *, original: MemberConfigSaveReqVO | None = None
    ) -> None:
        """校验配置范围与过期日期可计算性后幂等保存会员配置，并发首写冲突转锁定更新。"""
        self._validate_save_req(save_req_vo)
        values = save_req_vo.to_write_dict(fields=self.WRITE_FIELDS)
        try:
            await self._save_config_tx(values, original)
        except DatabaseException as error:
            if error.error_code is not DatabaseErrorCodes.UNIQUE_VIOLATION:
                raise
            updated = await self._update_existing_config_tx(values, original)
            if not updated:
                raise

    @transactional
    async def _save_config_tx(
        self,
        values: dict[str, object],
        original: MemberConfigSaveReqVO | None,
    ) -> None:
        if not await self._update_existing_config_tx(values, original):
            self._check_original(MemberConfigSaveReqVO(), original)
            await self.member_config_mapper.insert(MemberConfigDO(**values))

    @transactional
    async def _update_existing_config_tx(
        self,
        values: dict[str, object],
        original: MemberConfigSaveReqVO | None,
    ) -> bool:
        existing = await self.member_config_mapper.select_first()
        if existing is None:
            return False
        locked = await self.member_config_mapper.select_by_id_for_update(existing.id)
        if locked is None:
            return False
        self._check_original(locked, original)
        if values:
            await self.member_config_mapper.update_by_id(MemberConfigDO(id=locked.id, **values))
        return True

    @staticmethod
    def _check_original(
        current: MemberConfigDO | MemberConfigSaveReqVO,
        original: MemberConfigSaveReqVO | None,
    ) -> None:
        if original is not None and any(
            getattr(current, key) != getattr(original, key) for key in original.model_fields_set
        ):
            raise ServiceException(
                GlobalErrorCodeConstants.CONFLICT,
                msg="会员配置已更新，请刷新后重试",
                message_key="member.config.conflict",
            )

    @override
    async def get_config(self) -> MemberConfigDO | None:
        """获取会员配置，未配置时返回 None。"""
        return await self.member_config_mapper.select_first()

    @staticmethod
    def _validate_save_req(save_req_vo: MemberConfigSaveReqVO) -> None:
        for field_name, raw_value in (
            ("point_trade_deduct_unit_price", save_req_vo.point_trade_deduct_unit_price),
            ("point_trade_deduct_max_price", save_req_vo.point_trade_deduct_max_price),
            ("point_trade_give_point", save_req_vo.point_trade_give_point),
            ("point_expire_value", save_req_vo.point_expire_value),
        ):
            if (
                isinstance(raw_value, bool)
                or not isinstance(raw_value, int)
                or not (0 <= raw_value <= _MAX_INT32)
            ):
                raise IllegalArgumentException(msg=f"积分配置字段 {field_name} 超出允许范围")

        expire_type = save_req_vo.point_expire_type
        expire_value = save_req_vo.point_expire_value
        if (
            isinstance(expire_type, bool)
            or not isinstance(expire_type, int)
            or MemberPointExpireTypeEnum.get_by_code(expire_type) is None
        ):
            raise IllegalArgumentException(msg="积分过期策略不在允许范围内")

        today_utc = datetime.now(UTC).date()
        if expire_type == MemberPointExpireTypeEnum.FIXED_DAYS.code:
            if not (1 <= expire_value <= MemberConfigSaveReqVO.MAX_FIXED_EXPIRE_DAYS):
                raise IllegalArgumentException(msg="固定天数积分过期配置超出允许范围")
            try:
                target = today_utc + timedelta(days=expire_value)
                _ = datetime(target.year, target.month, target.day, 23, 59, 59) + timedelta(
                    hours=14
                )
            except (OverflowError, ValueError) as exc:
                raise IllegalArgumentException(
                    msg="固定天数积分过期配置超出可计算日期范围",
                    message_key="member.config.days_overflow",
                ) from exc
        elif expire_type == MemberPointExpireTypeEnum.FIXED_MONTHS.code:
            if not (1 <= expire_value <= MemberConfigSaveReqVO.MAX_FIXED_EXPIRE_MONTHS):
                raise IllegalArgumentException(msg="固定月数积分过期配置超出允许范围")
            try:
                total_months = today_utc.year * 12 + (today_utc.month - 1) + expire_value
                target_year, zero_based_month = divmod(total_months, 12)
                target_month = zero_based_month + 1
                max_day = calendar.monthrange(target_year, target_month)[1]
                target = date(target_year, target_month, min(today_utc.day, max_day))
                _ = datetime(target.year, target.month, target.day, 23, 59, 59) + timedelta(
                    hours=14
                )
            except (OverflowError, ValueError) as exc:
                raise IllegalArgumentException(
                    msg="固定月数积分过期配置超出可计算日期范围",
                    message_key="member.config.months_overflow",
                ) from exc
        elif expire_value != 0:
            raise IllegalArgumentException(msg="永不过期或年底清零策略的过期数值必须为 0")
