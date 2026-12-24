from __future__ import annotations

from sqlalchemy import BINARY, ColumnElement, Select, cast, literal, or_, select

from framework.common.page import PageResult
from framework.common.utils import StrUtils
from framework.starter_database.public import (
    BaseMapper,
)
from framework.starter_di.public import (
    mapper,
)
from module_system.controller.admin.sms.vo.log.sms_log_page_req_vo import SmsLogPageReqVO
from module_system.dal.dataobject.sms.sms_channel_do import SmsChannelDO
from module_system.dal.dataobject.sms.sms_log_do import SmsLogDO


def matches_sms_serial(serial: str) -> ColumnElement[bool]:
    """回执可能已绑定流水，MySQL 系默认排序规则下也须区分大小写。"""
    bound = SmsLogDO.api_serial_no
    serial_type = bound.type.with_variant(BINARY(), "mysql", "tidb", "oceanbase")
    return bound == cast(literal(serial), serial_type)


def sms_channel_for_update(channel_id: int | ColumnElement[int]) -> Select[tuple[int]]:
    """同一渠道的首次绑定共用一把行锁，不能只锁各自的空日志。"""
    return select(SmsChannelDO.id).where(SmsChannelDO.id == channel_id).with_for_update()


def sms_serial_available(channel_id: int, log_id: int, serial: str) -> ColumnElement[bool]:
    """写入时排除另一行已绑定的流水。限一行的派生表避免 MySQL 直接读更新目标。"""
    other = (
        select(SmsLogDO.id)
        .where(
            SmsLogDO.channel_id == channel_id,
            SmsLogDO.id != log_id,
            matches_sms_serial(serial),
        )
        .limit(1)
        .subquery()
    )
    return ~select(other.c.id).exists()


@mapper()
class SmsLogMapper(BaseMapper[SmsLogDO]):
    def __init__(self):
        super().__init__(SmsLogDO)

    async def select_page(self, req_vo: SmsLogPageReqVO) -> PageResult[SmsLogDO]:
        stmt = select(SmsLogDO)
        if req_vo.channel_id is not None:
            stmt = stmt.where(SmsLogDO.channel_id == req_vo.channel_id)
        if req_vo.template_id is not None:
            stmt = stmt.where(SmsLogDO.template_id == req_vo.template_id)
        if req_vo.mobile:
            escaped = StrUtils.escape_like(req_vo.mobile)
            stmt = stmt.where(SmsLogDO.mobile.ilike(f"%{escaped}%", escape="\\"))
        if req_vo.send_status is not None:
            stmt = stmt.where(SmsLogDO.send_status == req_vo.send_status)
        if req_vo.send_time is not None:
            start_time, end_time = req_vo.send_time
            stmt = stmt.where(SmsLogDO.send_time.between(start_time, end_time))
        if req_vo.receive_status is not None:
            stmt = stmt.where(SmsLogDO.receive_status == req_vo.receive_status)
        if req_vo.receive_time is not None:
            start_time, end_time = req_vo.receive_time
            stmt = stmt.where(SmsLogDO.receive_time.between(start_time, end_time))
        stmt = stmt.order_by(SmsLogDO.id.desc())
        return await self.paginate_query(stmt, req_vo)

    async def select_list_by_receive_locator(
        self,
        *,
        channel_id: int,
        log_id: int | None,
        api_serial_no: str | None,
    ) -> list[SmsLogDO]:
        """同渠道按所有已给标识取并集，第二行即足以证明歧义。"""
        if log_id is not None and api_serial_no is not None:
            channel = await self.execute(sms_channel_for_update(channel_id))
            if channel.scalar_one_or_none() is None:
                return []
        locators = []
        if log_id is not None:
            locators.append(SmsLogDO.id == log_id)
        if api_serial_no is not None:
            locators.append(matches_sms_serial(api_serial_no))
        if not locators:
            raise ValueError("短信回执必须提供日志编号或流水号")
        stmt = (
            select(SmsLogDO)
            .where(SmsLogDO.channel_id == channel_id, or_(*locators))
            .limit(2)
            .with_for_update()
        )
        result = await self.execute(stmt)
        return list(result.scalars().all())
