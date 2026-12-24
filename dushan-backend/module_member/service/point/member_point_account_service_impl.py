import calendar
from collections.abc import Collection
from datetime import UTC, date, datetime, timedelta
from typing import override

from loguru import logger

from framework.common.dates import DateUtils
from framework.common.exception import (
    ConfigurationException,
    GlobalErrorCodeConstants,
    IllegalArgumentException,
    ServiceException,
)
from framework.common.utils import IdUtils
from framework.starter_database.public import (
    DatabaseErrorCodes,
    DatabaseException,
    SessionProvider,
    transactional,
)
from framework.starter_di.public import Inject, service
from module_member.dal.dataobject.point.member_point_account_do import MemberPointAccountDO
from module_member.dal.dataobject.point.member_point_record_do import MemberPointRecordDO
from module_member.dal.dataobject.user.member_user_do import MemberUserDO
from module_member.dal.mapper.point.member_point_account_mapper import MemberPointAccountMapper
from module_member.dal.mapper.point.member_point_record_mapper import MemberPointRecordMapper
from module_member.dal.mapper.user.member_user_mapper import MemberUserMapper
from module_member.definitions.constants.error_code_constants import ErrorCodeConstants
from module_member.definitions.enums.config.member_point_expire_type_enum import (
    MemberPointExpireTypeEnum,
)
from module_member.definitions.enums.point.member_point_action_enum import MemberPointActionEnum
from module_member.definitions.enums.point.member_point_biz_type_enum import (
    MemberPointBizTypeEnum,
)
from module_member.service.config.member_config_service import MemberConfigService
from module_member.service.point.bo.member_point_operate_bo import MemberPointOperateBO
from module_member.service.point.member_point_account_service import MemberPointAccountService
from module_member.service.segment.member_segment_service import MemberSegmentService

_MAX_INT32 = 2_147_483_647
_BALANCE_OP_ACTIONS = (MemberPointActionEnum.ADD.code, MemberPointActionEnum.REDUCE.code)


@service(interface=MemberPointAccountService)
class MemberPointAccountServiceImpl(MemberPointAccountService):
    """会员积分账户服务实现，保证批次到期核销、冻解守恒、载荷绑定防重与余额镜像同步。"""

    member_point_account_mapper: MemberPointAccountMapper = Inject()
    member_point_record_mapper: MemberPointRecordMapper = Inject()
    member_user_mapper: MemberUserMapper = Inject()
    member_config_service: MemberConfigService = Inject()
    member_segment_service: MemberSegmentService = Inject()
    database: SessionProvider = Inject()
    date_utils: DateUtils = Inject()

    @staticmethod
    def calculate_expire_time(
        now: datetime,
        date_utils: DateUtils,
        expire_type: int,
        expire_value: int,
    ) -> datetime | None:
        """按日期工具配置的本地时区计算积分过期时刻，并以 UTC naive 返回。"""
        now_utc = now.replace(tzinfo=UTC) if now.tzinfo is None else now.astimezone(UTC)
        local_date = date_utils.to_timezone(now_utc).date()

        if expire_type == MemberPointExpireTypeEnum.NEVER.code:
            return None
        if expire_type == MemberPointExpireTypeEnum.FIXED_DAYS.code:
            if (
                isinstance(expire_value, bool)
                or not isinstance(expire_value, int)
                or expire_value <= 0
            ):
                raise ConfigurationException(
                    msg="固定天数积分过期配置要求过期天数必须为正整数",
                    message_key="member.config.days_positive",
                )
            try:
                target_date = local_date + timedelta(days=expire_value)
            except (OverflowError, ValueError) as exc:
                raise ConfigurationException(
                    msg="固定天数积分过期配置超出可计算日期范围",
                    message_key="member.config.days_overflow",
                ) from exc
        elif expire_type == MemberPointExpireTypeEnum.FIXED_MONTHS.code:
            if (
                isinstance(expire_value, bool)
                or not isinstance(expire_value, int)
                or expire_value <= 0
            ):
                raise ConfigurationException(
                    msg="固定月数积分过期配置要求过期月数必须为正整数",
                    message_key="member.config.months_positive",
                )
            try:
                total_months = local_date.year * 12 + (local_date.month - 1) + expire_value
                target_year, zero_based_month = divmod(total_months, 12)
                target_month = zero_based_month + 1
                max_day = calendar.monthrange(target_year, target_month)[1]
                target_date = date(target_year, target_month, min(local_date.day, max_day))
            except (OverflowError, ValueError) as exc:
                raise ConfigurationException(
                    msg="固定月数积分过期配置超出可计算日期范围",
                    message_key="member.config.months_overflow",
                ) from exc
        elif expire_type == MemberPointExpireTypeEnum.END_OF_YEAR.code:
            target_date = date(local_date.year, 12, 31)
        else:
            raise ConfigurationException(
                msg="不支持的积分过期策略：{}",
                message_key="member.config.unsupported_policy",
                format_args=(expire_type,),
            )

        try:
            local_end = date_utils.build_time(
                target_date.year, target_date.month, target_date.day, 23, 59, 59
            )
            return date_utils.to_utc(local_end).replace(tzinfo=None)
        except (OverflowError, ValueError) as exc:
            raise ConfigurationException(
                msg="积分过期时间超出可计算日期范围",
                message_key="member.config.expiration_overflow",
            ) from exc

    @staticmethod
    def _normalize_utc_naive(now: datetime | None) -> datetime:
        """统一转换为数据库存储使用的 UTC naive 时间。"""
        if now is None:
            return datetime.now(UTC).replace(tzinfo=None)
        if now.tzinfo is None:
            return now
        return now.astimezone(UTC).replace(tzinfo=None)

    @override
    async def get_point_account(self, user_id: int) -> MemberPointAccountDO | None:
        """查询会员积分账户，未建户时返回 None。"""
        return await self.member_point_account_mapper.select_by_user_id(user_id)

    @override
    async def get_point_account_list(self, user_ids: Collection[int]) -> list[MemberPointAccountDO]:
        """按会员编号集合批量查询积分账户。"""
        return await self.member_point_account_mapper.select_by_user_ids(user_ids)

    @override
    async def add_point(self, req_bo: MemberPointOperateBO, *, now: datetime | None = None) -> None:
        """原子增加会员积分，遇并发唯一键冲突时校验载荷一致后幂等返回。"""
        try:
            await self._add_point_tx(req_bo, now=now)
        except DatabaseException as error:
            if error.error_code is DatabaseErrorCodes.UNIQUE_VIOLATION:
                await self._verify_unique_violation_idempotency(
                    req_bo, MemberPointActionEnum.ADD, req_bo.point, error
                )
                return
            raise

    @transactional
    async def _add_point_tx(
        self, req_bo: MemberPointOperateBO, *, now: datetime | None = None
    ) -> None:
        biz_type = self._require_biz_type(req_bo.biz_type)
        account = await self._get_or_create_point_account_for_update(req_bo.user_id)

        if await self._check_existing_idempotency(req_bo, MemberPointActionEnum.ADD, req_bo.point):
            return

        if (
            account.balance + req_bo.point > _MAX_INT32
            or account.total_earned + req_bo.point > _MAX_INT32
        ):
            raise IllegalArgumentException(
                msg="积分余额或累计获得积分超出允许范围",
                message_key="member.point_record.balance_out_of_range",
            )

        expire_time: datetime | None = None
        config = await self.member_config_service.get_config()
        if config is not None:
            now_utc = self._normalize_utc_naive(now)
            expire_time = self.calculate_expire_time(
                now_utc, self.date_utils, config.point_expire_type, config.point_expire_value
            )

        rows = await self.member_point_account_mapper.update_balance_by_id(
            account.id, inc_balance=req_bo.point, inc_earned=req_bo.point
        )
        if rows == 0:
            raise ServiceException(ErrorCodeConstants.USER_POINT_ACCOUNT_NOT_EXISTS)

        updated_account = await self._require_locked_account_by_id(account.id)
        title = req_bo.title if req_bo.title is not None else biz_type.label
        description = (
            req_bo.description
            if req_bo.description is not None
            else biz_type.format_description(req_bo.point)
        )
        record = MemberPointRecordDO(
            user_id=req_bo.user_id,
            biz_id=req_bo.biz_id,
            biz_type=req_bo.biz_type,
            action=MemberPointActionEnum.ADD.code,
            title=title,
            description=description,
            point=req_bo.point,
            total_point=updated_account.balance,
            expire_time=expire_time,
            remaining_point=req_bo.point,
            frozen_point=0,
        )
        await self.member_point_record_mapper.insert(record)
        await self._sync_user_point(req_bo.user_id, updated_account.balance)
        await self.member_segment_service.invalidate_segments_by_fields(("point",))

    @override
    async def reduce_point(
        self, req_bo: MemberPointOperateBO, *, now: datetime | None = None
    ) -> None:
        """原子扣减会员积分，锁内先结清到期批次、核对批次守恒，并发唯一冲突校验载荷一致。"""
        try:
            await self._reduce_point_tx(req_bo, now=now)
        except DatabaseException as error:
            if error.error_code is DatabaseErrorCodes.UNIQUE_VIOLATION:
                await self._verify_unique_violation_idempotency(
                    req_bo, MemberPointActionEnum.REDUCE, -req_bo.point, error
                )
                return
            raise

    @transactional
    async def _reduce_point_tx(
        self, req_bo: MemberPointOperateBO, *, now: datetime | None = None
    ) -> None:
        biz_type = self._require_biz_type(req_bo.biz_type)
        account = await self._get_or_create_point_account_for_update(req_bo.user_id)

        if await self._check_existing_idempotency(
            req_bo, MemberPointActionEnum.REDUCE, -req_bo.point
        ):
            return

        now_utc = self._normalize_utc_naive(now)
        account, available = await self._settle_expired_available_for_user(
            req_bo.user_id, account, now_utc
        )

        if account.balance < req_bo.point:
            raise ServiceException(ErrorCodeConstants.USER_POINT_NOT_ENOUGH)
        if account.total_used + req_bo.point > _MAX_INT32:
            raise IllegalArgumentException(
                msg="累计使用积分超出允许范围", message_key="member.point_record.spent_out_of_range"
            )

        rows = await self.member_point_account_mapper.update_balance_by_id(
            account.id, inc_balance=-req_bo.point, inc_used=req_bo.point
        )
        if rows == 0:
            raise ServiceException(ErrorCodeConstants.USER_POINT_NOT_ENOUGH)

        point_to_deduct = req_bo.point
        for item in available:
            if point_to_deduct <= 0:
                break
            take = min(item.remaining_point, point_to_deduct)
            await self.member_point_record_mapper.update_remaining_point(
                item.id, item.remaining_point - take
            )
            point_to_deduct -= take

        if point_to_deduct != 0:
            raise ServiceException(
                GlobalErrorCodeConstants.CONFLICT,
                req_bo.point,
                point_to_deduct,
                msg="会员积分账本不平：待扣减 {} 仍有 {} 未能匹配有效批次",
                message_key="member.point_record.deduction_mismatch",
            )

        updated_account = await self._require_locked_account_by_id(account.id)
        title = req_bo.title if req_bo.title is not None else biz_type.label
        description = (
            req_bo.description
            if req_bo.description is not None
            else biz_type.format_description(req_bo.point)
        )
        record = MemberPointRecordDO(
            user_id=req_bo.user_id,
            biz_id=req_bo.biz_id,
            biz_type=req_bo.biz_type,
            action=MemberPointActionEnum.REDUCE.code,
            title=title,
            description=description,
            point=-req_bo.point,
            total_point=updated_account.balance,
            expire_time=None,
            remaining_point=0,
            frozen_point=0,
        )
        await self.member_point_record_mapper.insert(record)
        await self._sync_user_point(req_bo.user_id, updated_account.balance)
        await self.member_segment_service.invalidate_segments_by_fields(("point",))

    @override
    async def freeze_point(
        self, req_bo: MemberPointOperateBO, *, now: datetime | None = None
    ) -> None:
        """原子冻结会员积分，锁内先结清到期批次、按原批次转入冻结额并校验唯一冲突载荷。"""
        try:
            await self._freeze_point_tx(req_bo, now=now)
        except DatabaseException as error:
            if error.error_code is DatabaseErrorCodes.UNIQUE_VIOLATION:
                await self._verify_unique_violation_idempotency(
                    req_bo, MemberPointActionEnum.FREEZE, -req_bo.point, error
                )
                return
            raise

    @transactional
    async def _freeze_point_tx(
        self, req_bo: MemberPointOperateBO, *, now: datetime | None = None
    ) -> None:
        biz_type = self._require_biz_type(req_bo.biz_type)
        account = await self._get_or_create_point_account_for_update(req_bo.user_id)

        if await self._check_existing_idempotency(
            req_bo, MemberPointActionEnum.FREEZE, -req_bo.point
        ):
            return

        now_utc = self._normalize_utc_naive(now)
        account, available = await self._settle_expired_available_for_user(
            req_bo.user_id, account, now_utc
        )

        if account.balance < req_bo.point:
            raise ServiceException(ErrorCodeConstants.USER_POINT_NOT_ENOUGH)
        if account.frozen + req_bo.point > _MAX_INT32:
            raise IllegalArgumentException(msg="冻结积分总额超出允许范围")

        rows = await self.member_point_account_mapper.update_balance_by_id(
            account.id, inc_balance=-req_bo.point, inc_frozen=req_bo.point
        )
        if rows == 0:
            raise ServiceException(ErrorCodeConstants.USER_POINT_NOT_ENOUGH)

        point_to_freeze = req_bo.point
        for item in available:
            if point_to_freeze <= 0:
                break
            take = min(item.remaining_point, point_to_freeze)
            await self.member_point_record_mapper.update_batch_points(
                item.id,
                remaining_point=item.remaining_point - take,
                frozen_point=item.frozen_point + take,
            )
            point_to_freeze -= take

        if point_to_freeze != 0:
            raise ServiceException(
                GlobalErrorCodeConstants.CONFLICT,
                msg=f"会员积分账本不平：待冻结 {req_bo.point} 仍有 {point_to_freeze} 未能匹配有效批次",
            )

        updated_account = await self._require_locked_account_by_id(account.id)
        title = req_bo.title if req_bo.title is not None else biz_type.label
        description = (
            req_bo.description
            if req_bo.description is not None
            else biz_type.format_description(req_bo.point)
        )
        record = MemberPointRecordDO(
            user_id=req_bo.user_id,
            biz_id=req_bo.biz_id,
            biz_type=req_bo.biz_type,
            action=MemberPointActionEnum.FREEZE.code,
            title=title,
            description=description,
            point=-req_bo.point,
            total_point=updated_account.balance,
            expire_time=None,
            remaining_point=0,
            frozen_point=0,
        )
        await self.member_point_record_mapper.insert(record)
        await self._sync_user_point(req_bo.user_id, updated_account.balance)
        await self.member_segment_service.invalidate_segments_by_fields(("point",))

    @override
    async def unfreeze_point(
        self, req_bo: MemberPointOperateBO, *, now: datetime | None = None
    ) -> None:
        """原子解冻会员积分，原批次未到期部分返还可用余额，已到期部分转入过期核销。"""
        try:
            await self._unfreeze_point_tx(req_bo, now=now)
        except DatabaseException as error:
            if error.error_code is DatabaseErrorCodes.UNIQUE_VIOLATION:
                await self._verify_unique_violation_idempotency(
                    req_bo, MemberPointActionEnum.UNFREEZE, req_bo.point, error
                )
                return
            raise

    @transactional
    async def _unfreeze_point_tx(
        self, req_bo: MemberPointOperateBO, *, now: datetime | None = None
    ) -> None:
        biz_type = self._require_biz_type(req_bo.biz_type)
        account = await self._get_or_create_point_account_for_update(req_bo.user_id)

        if await self._check_existing_idempotency(
            req_bo, MemberPointActionEnum.UNFREEZE, req_bo.point
        ):
            return

        now_utc = self._normalize_utc_naive(now)
        account, _ = await self._settle_expired_available_for_user(req_bo.user_id, account, now_utc)

        if account.frozen < req_bo.point:
            raise ServiceException(ErrorCodeConstants.USER_POINT_FROZEN_NOT_ENOUGH)

        frozen_batches = await self.member_point_record_mapper.select_frozen_records_for_update(
            req_bo.user_id, expected_total=account.frozen
        )
        frozen_sum = sum(item.frozen_point for item in frozen_batches)
        if frozen_sum != account.frozen:
            raise ServiceException(
                GlobalErrorCodeConstants.CONFLICT,
                msg=f"会员积分账本不平：冻结批次之和 {frozen_sum} 与账户冻结额 {account.frozen} 不一致",
            )
        point_to_unfreeze = req_bo.point
        restored_amount = 0
        expired_amount = 0
        for item in frozen_batches:
            if point_to_unfreeze <= 0:
                break
            take = min(item.frozen_point, point_to_unfreeze)
            if item.expire_time is not None and item.expire_time <= now_utc:
                new_remaining = item.remaining_point
                expired_amount += take
            else:
                new_remaining = item.remaining_point + take
                restored_amount += take
            await self.member_point_record_mapper.update_batch_points(
                item.id,
                remaining_point=new_remaining,
                frozen_point=item.frozen_point - take,
            )
            point_to_unfreeze -= take

        if point_to_unfreeze != 0:
            raise ServiceException(
                GlobalErrorCodeConstants.CONFLICT,
                msg=f"会员积分账本不平：待解冻 {req_bo.point} 仍有 {point_to_unfreeze} 未能匹配冻结批次",
            )
        if account.total_expired + expired_amount > _MAX_INT32:
            raise IllegalArgumentException(msg="累计过期积分超出允许范围")

        rows = await self.member_point_account_mapper.update_balance_by_id(
            account.id,
            inc_balance=restored_amount,
            inc_frozen=-req_bo.point,
            inc_expired=expired_amount,
        )
        if rows == 0:
            raise ServiceException(ErrorCodeConstants.USER_POINT_FROZEN_NOT_ENOUGH)

        updated_account = await self._require_locked_account_by_id(account.id)
        title = req_bo.title if req_bo.title is not None else biz_type.label
        description = (
            req_bo.description
            if req_bo.description is not None
            else biz_type.format_description(req_bo.point)
        )
        unfreeze_record = MemberPointRecordDO(
            user_id=req_bo.user_id,
            biz_id=req_bo.biz_id,
            biz_type=req_bo.biz_type,
            action=MemberPointActionEnum.UNFREEZE.code,
            title=title,
            description=description,
            point=req_bo.point,
            total_point=updated_account.balance,
            expire_time=None,
            remaining_point=0,
            frozen_point=0,
        )
        await self.member_point_record_mapper.insert(unfreeze_record)
        if expired_amount > 0:
            expire_biz = MemberPointBizTypeEnum.EXPIRE
            expire_record = MemberPointRecordDO(
                user_id=req_bo.user_id,
                biz_id=f"expire:{IdUtils.simple_uuid()}",
                biz_type=expire_biz.code,
                action=MemberPointActionEnum.EXPIRE.code,
                title=expire_biz.label,
                description=expire_biz.format_description(expired_amount),
                point=-expired_amount,
                total_point=updated_account.balance,
                expire_time=None,
                remaining_point=0,
                frozen_point=0,
            )
            await self.member_point_record_mapper.insert(expire_record)
        await self._sync_user_point(req_bo.user_id, updated_account.balance)
        await self.member_segment_service.invalidate_segments_by_fields(("point",))

    @override
    async def expire_point_records(
        self, *, now: datetime | None = None, batch_size: int = 500
    ) -> tuple[int, int]:
        """按批次清理已到期可用积分记录，仅使用 member.point.expire 授权表。"""
        now_utc = self._normalize_utc_naive(now)
        affected_users: set[int] = set()
        total_expired_points = 0

        while True:
            batch_users, batch_points, fetched = await self._expire_single_batch(
                now_utc, batch_size
            )
            affected_users.update(batch_users)
            total_expired_points += batch_points
            if fetched < batch_size:
                break

        return len(affected_users), total_expired_points

    @transactional
    async def _expire_single_batch(
        self, now_utc: datetime, batch_size: int
    ) -> tuple[set[int], int, int]:
        candidates = await self.member_point_record_mapper.select_expired_available_records(
            now_utc, batch_size
        )
        if not candidates:
            return set(), 0, 0

        record_ids_by_user: dict[int, list[int]] = {}
        for item in candidates:
            record_ids_by_user.setdefault(item.user_id, []).append(item.id)

        biz_type = MemberPointBizTypeEnum.EXPIRE
        affected_users: set[int] = set()
        total_expired = 0

        for user_id in sorted(record_ids_by_user):
            user = await self.member_user_mapper.select_by_id_for_update(user_id)
            if user is None:
                # 候选查询后、取得行锁前会员可能已注销，保留该会员的历史流水。
                continue
            account = await self.member_point_account_mapper.select_by_user_id(user_id)
            if account is not None:
                account = await self.member_point_account_mapper.select_by_id_for_update(account.id)
            locked_records = await self.member_point_record_mapper.select_by_ids_for_update(
                record_ids_by_user[user_id]
            )
            expired_items = [
                item
                for item in locked_records
                if item.remaining_point > 0
                and item.expire_time is not None
                and item.expire_time <= now_utc
            ]
            expired_amount = sum(item.remaining_point for item in expired_items)
            if expired_amount == 0:
                continue

            if account is None:
                raise ServiceException(ErrorCodeConstants.USER_POINT_ACCOUNT_NOT_EXISTS)
            if account.balance < expired_amount:
                raise ServiceException(
                    GlobalErrorCodeConstants.CONFLICT,
                    msg=f"会员积分账本不平：待过期 {expired_amount} 超过账户余额 {account.balance}",
                )
            if account.total_expired + expired_amount > _MAX_INT32:
                raise IllegalArgumentException(msg="累计过期积分超出允许范围")

            for item in expired_items:
                await self.member_point_record_mapper.update_remaining_point(item.id, 0)

            rows = await self.member_point_account_mapper.update_balance_by_id(
                account.id, inc_balance=-expired_amount, inc_expired=expired_amount
            )
            if rows == 0:
                raise ServiceException(
                    GlobalErrorCodeConstants.CONFLICT,
                    msg="会员积分过期核销失败，账户余额状态冲突",
                )

            updated_account = await self._require_locked_account_by_id(account.id)
            expire_record = MemberPointRecordDO(
                user_id=user_id,
                biz_id=f"expire:{IdUtils.simple_uuid()}",
                biz_type=biz_type.code,
                action=MemberPointActionEnum.EXPIRE.code,
                title=biz_type.label,
                description=biz_type.format_description(expired_amount),
                point=-expired_amount,
                total_point=updated_account.balance,
                expire_time=None,
                remaining_point=0,
                frozen_point=0,
            )
            await self.member_point_record_mapper.insert(expire_record)
            await self._sync_user_point(user_id, updated_account.balance)
            affected_users.add(user_id)
            total_expired += expired_amount

        if affected_users:
            await self.member_segment_service.invalidate_segments_by_fields(("point",))
        return affected_users, total_expired, len(candidates)

    async def _settle_expired_available_for_user(
        self, user_id: int, account: MemberPointAccountDO, now_utc: datetime
    ) -> tuple[MemberPointAccountDO, list[MemberPointRecordDO]]:
        """在当前会员锁内按账户余额守恒核对并锁住全部剩余可用批次，先结清到期批次再返回未到期 FIFO 批次。"""
        remaining_batches = (
            await self.member_point_record_mapper.select_remaining_records_for_update(
                user_id, expected_total=account.balance
            )
        )
        remaining_sum = sum(item.remaining_point for item in remaining_batches)
        if remaining_sum != account.balance:
            raise ServiceException(
                GlobalErrorCodeConstants.CONFLICT,
                remaining_sum,
                account.balance,
                msg="会员积分账本不平：可用批次之和 {} 与账户余额 {} 不一致",
                message_key="member.point_record.balance_mismatch",
            )

        expired_items = [
            item
            for item in remaining_batches
            if item.expire_time is not None and item.expire_time <= now_utc
        ]
        available_items = [
            item
            for item in remaining_batches
            if item.expire_time is None or item.expire_time > now_utc
        ]
        if not expired_items:
            return account, available_items

        expired_amount = sum(item.remaining_point for item in expired_items)
        if account.balance < expired_amount:
            raise ServiceException(
                GlobalErrorCodeConstants.CONFLICT,
                expired_amount,
                account.balance,
                msg="会员积分账本不平：待过期 {} 超过账户余额 {}",
                message_key="member.point_record.expiration_mismatch",
            )
        if account.total_expired + expired_amount > _MAX_INT32:
            raise IllegalArgumentException(
                msg="累计过期积分超出允许范围",
                message_key="member.point_record.expired_out_of_range",
            )

        for item in expired_items:
            await self.member_point_record_mapper.update_remaining_point(item.id, 0)

        rows = await self.member_point_account_mapper.update_balance_by_id(
            account.id, inc_balance=-expired_amount, inc_expired=expired_amount
        )
        if rows == 0:
            raise ServiceException(
                GlobalErrorCodeConstants.CONFLICT,
                msg="会员积分过期核销失败，账户余额状态冲突",
                message_key="member.point_record.expiration_conflict",
            )

        updated_account = await self._require_locked_account_by_id(account.id)
        expire_biz = MemberPointBizTypeEnum.EXPIRE
        expire_record = MemberPointRecordDO(
            user_id=user_id,
            biz_id=f"expire:{IdUtils.simple_uuid()}",
            biz_type=expire_biz.code,
            action=MemberPointActionEnum.EXPIRE.code,
            title=expire_biz.label,
            description=expire_biz.format_description(expired_amount),
            point=-expired_amount,
            total_point=updated_account.balance,
            expire_time=None,
            remaining_point=0,
            frozen_point=0,
        )
        await self.member_point_record_mapper.insert(expire_record)
        await self._sync_user_point(user_id, updated_account.balance)
        return updated_account, available_items

    async def _find_existing_biz_records(
        self, req_bo: MemberPointOperateBO, expected_action: MemberPointActionEnum
    ) -> list[MemberPointRecordDO]:
        """按业务键策略从主库查询同键已有流水（管理员调账全局按业务键核对，增减防同键反向）。"""
        if req_bo.biz_type == MemberPointBizTypeEnum.ADMIN.code:
            return await self.member_point_record_mapper.select_list_by_biz_type_and_biz_id(
                req_bo.biz_type, req_bo.biz_id
            )
        if expected_action.code in _BALANCE_OP_ACTIONS:
            return await self.member_point_record_mapper.select_by_user_biz_actions(
                req_bo.user_id, req_bo.biz_type, req_bo.biz_id, _BALANCE_OP_ACTIONS
            )
        existing = await self.member_point_record_mapper.select_by_biz_key(
            req_bo.user_id, req_bo.biz_type, req_bo.biz_id, expected_action.code
        )
        return [] if existing is None else [existing]

    @staticmethod
    def _assert_records_match_request(
        records: list[MemberPointRecordDO],
        req_bo: MemberPointOperateBO,
        expected_action: MemberPointActionEnum,
        expected_signed_point: int,
    ) -> None:
        """核对同业务键已有流水与当前请求的主体、动作和变动额完全一致，差异即报幂等冲突。"""
        if len(records) > 1:
            raise ServiceException(
                GlobalErrorCodeConstants.CONFLICT,
                req_bo.biz_type,
                req_bo.biz_id,
                msg="积分业务键存在冲突记录：biz_type={} biz_id={}",
                message_key="member.point_record.duplicate_reference",
            )
        existing = records[0]
        if (
            existing.user_id != req_bo.user_id
            or existing.biz_type != req_bo.biz_type
            or existing.biz_id != req_bo.biz_id
            or existing.action != expected_action.code
            or existing.point != expected_signed_point
        ):
            raise ServiceException(
                GlobalErrorCodeConstants.CONFLICT,
                req_bo.biz_type,
                req_bo.biz_id,
                existing.user_id,
                existing.action,
                existing.point,
                req_bo.user_id,
                expected_action.code,
                expected_signed_point,
                msg=(
                    "积分业务键载荷冲突：biz_type={} biz_id={} 已存在 user_id={} action={} "
                    "point={}，与本次 user_id={} action={} point={} 不一致"
                ),
                message_key="member.point_record.reference_conflict",
            )

    async def _check_existing_idempotency(
        self,
        req_bo: MemberPointOperateBO,
        expected_action: MemberPointActionEnum,
        expected_signed_point: int,
    ) -> bool:
        """锁内检查同业务键流水：不存在返回 False；载荷一致返回 True；载荷冲突直接抛异常。"""
        records = await self._find_existing_biz_records(req_bo, expected_action)
        if not records:
            return False
        self._assert_records_match_request(records, req_bo, expected_action, expected_signed_point)
        return True

    async def _verify_unique_violation_idempotency(
        self,
        req_bo: MemberPointOperateBO,
        expected_action: MemberPointActionEnum,
        expected_signed_point: int,
        error: DatabaseException,
    ) -> None:
        """唯一冲突后回查主库确认载荷一致；查无对应流水重抛原异常，载荷不一致报幂等冲突。"""
        records = await self._find_existing_biz_records(req_bo, expected_action)
        if not records:
            raise error
        try:
            self._assert_records_match_request(
                records, req_bo, expected_action, expected_signed_point
            )
        except ServiceException as conflict:
            raise conflict from error
        logger.info(
            "积分操作幂等防重拦截 user_id={} biz_type={} biz_id={} action={} point={}",
            req_bo.user_id,
            req_bo.biz_type,
            req_bo.biz_id,
            expected_action.code,
            expected_signed_point,
        )

    async def _get_or_create_point_account_for_update(self, user_id: int) -> MemberPointAccountDO:
        """在事务内先锁会员行，再非锁定查找账户；无账户时直接建户，避免 MySQL 间隙锁死锁。"""
        user = await self.member_user_mapper.select_by_id_for_update(user_id)
        if user is None:
            raise ServiceException(ErrorCodeConstants.USER_NOT_EXISTS)

        account = await self.member_point_account_mapper.select_by_user_id(user_id)
        if account is not None:
            return await self._require_locked_account_by_id(account.id)

        created = MemberPointAccountDO(
            user_id=user_id,
            balance=0,
            total_earned=0,
            total_used=0,
            total_expired=0,
            frozen=0,
            version=0,
        )
        try:
            async with self.database.transaction(propagation="nested") as session:
                session.add(created)
                await session.flush()
            return created
        except DatabaseException as error:
            if error.error_code is not DatabaseErrorCodes.UNIQUE_VIOLATION:
                raise

        return await self._require_locked_account(user_id)

    async def _require_locked_account(self, user_id: int) -> MemberPointAccountDO:
        account = await self.member_point_account_mapper.select_by_user_id_for_update(user_id)
        if account is None:
            raise ServiceException(ErrorCodeConstants.USER_POINT_ACCOUNT_NOT_EXISTS)
        return account

    async def _require_locked_account_by_id(self, account_id: int) -> MemberPointAccountDO:
        account = await self.member_point_account_mapper.select_by_id_for_update(account_id)
        if account is None:
            raise ServiceException(ErrorCodeConstants.USER_POINT_ACCOUNT_NOT_EXISTS)
        return account

    async def _sync_user_point(self, user_id: int, balance: int) -> None:
        """按主键直接同步 member_user.point，避免外层事务旧实体缓存跳过落库更新。"""
        rows = await self.member_user_mapper.update_by_condition(
            {"point": balance}, MemberUserDO.id == user_id
        )
        if rows == 0:
            raise ServiceException(ErrorCodeConstants.USER_NOT_EXISTS)

    @staticmethod
    def _require_biz_type(biz_type_code: int) -> MemberPointBizTypeEnum:
        biz_type = MemberPointBizTypeEnum.get_by_code(biz_type_code)
        if biz_type is None:
            raise ServiceException(ErrorCodeConstants.POINT_RECORD_BIZ_NOT_SUPPORT)
        return biz_type
