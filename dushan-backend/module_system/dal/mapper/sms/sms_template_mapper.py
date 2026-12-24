from __future__ import annotations

from collections.abc import Collection

from sqlalchemy import func, or_, select

from framework.common.page import PageResult
from framework.common.utils import StrUtils
from framework.starter_database.public import (
    BaseMapper,
)
from framework.starter_di.public import (
    mapper,
)
from module_system.controller.admin.sms.vo.template.sms_template_page_req_vo import (
    SmsTemplatePageReqVO,
)
from module_system.dal.dataobject.sms.sms_template_do import SmsTemplateDO
from module_system.definitions.enums.sms.sms_template_type_enum import SmsTemplateTypeEnum


@mapper()
class SmsTemplateMapper(BaseMapper[SmsTemplateDO]):
    def __init__(self):
        super().__init__(SmsTemplateDO)

    async def select_by_code(self, code: str) -> SmsTemplateDO | None:
        stmt = select(SmsTemplateDO).where(SmsTemplateDO.code == code)
        result = await self.read(stmt)
        return result.scalar_one_or_none()

    async def select_page(self, req_vo: SmsTemplatePageReqVO) -> PageResult[SmsTemplateDO]:
        stmt = select(SmsTemplateDO)
        if req_vo.type is not None:
            stmt = stmt.where(SmsTemplateDO.type == req_vo.type)
        if req_vo.status is not None:
            stmt = stmt.where(SmsTemplateDO.status == req_vo.status)
        if req_vo.code:
            escaped_code = StrUtils.escape_like(req_vo.code)
            stmt = stmt.where(SmsTemplateDO.code.ilike(f"%{escaped_code}%", escape="\\"))
        if req_vo.content:
            escaped_content = StrUtils.escape_like(req_vo.content)
            stmt = stmt.where(SmsTemplateDO.content.ilike(f"%{escaped_content}%", escape="\\"))
        if req_vo.channel_id is not None:
            stmt = stmt.where(SmsTemplateDO.channel_id == req_vo.channel_id)
        if req_vo.create_time is not None:
            start_time, end_time = req_vo.create_time
            stmt = stmt.where(SmsTemplateDO.create_time.between(start_time, end_time))
        stmt = stmt.order_by(SmsTemplateDO.id.desc())
        return await self.paginate_query(stmt, req_vo)

    async def select_count_by_channel_id(self, channel_id: int) -> int:
        stmt = select(func.count()).where(SmsTemplateDO.channel_id == channel_id)
        result = await self.read(stmt)
        return result.scalar_one()

    async def exists_verification_template_by_channel_id(
        self, channel_id: int, verification_codes: Collection[str]
    ) -> bool:
        """检查渠道下是否存在验证码类型或验证码场景模板。"""
        stmt = (
            select(func.count())
            .select_from(SmsTemplateDO)
            .where(
                SmsTemplateDO.channel_id == channel_id,
                or_(
                    SmsTemplateDO.type == SmsTemplateTypeEnum.VERIFICATION_CODE.code,
                    SmsTemplateDO.code.in_(verification_codes),
                ),
            )
        )
        result = await self.read(stmt)
        return result.scalar_one() > 0
