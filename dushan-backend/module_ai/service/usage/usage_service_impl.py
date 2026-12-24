from typing import override

from sqlalchemy import case, func, select

from framework.common.exception import ServiceException
from framework.common.page import PageResult
from framework.starter_ai.public import Turn, Usage
from framework.starter_database.public import SessionProvider
from framework.starter_di.public import Inject, service
from module_ai.controller.admin.usage.vo.usage_filter_req_vo import UsageFilterReqVO
from module_ai.controller.admin.usage.vo.usage_query_req_vo import UsageQueryReqVO
from module_ai.controller.admin.usage.vo.usage_record_vo import UsageRecordVO
from module_ai.controller.admin.usage.vo.usage_summary_resp_vo import UsageSummaryRespVO
from module_ai.dal.dataobject.chat.ai_message_do import AiMessageDO
from module_ai.dal.dataobject.model.ai_model_do import AiModelDO
from module_ai.dal.dataobject.usage.ai_usage_do import AiUsageDO
from module_ai.dal.mapper.usage.ai_usage_mapper import AiUsageMapper
from module_ai.definitions.constants.error_code_constants import ErrorCodeConstants as Errors
from module_ai.service.chat.chat_service import ChatService
from module_ai.service.usage.usage_service import UsageService


@service(interface=UsageService)
class UsageServiceImpl(UsageService):
    database: SessionProvider = Inject()
    chat: ChatService = Inject()
    usage: AiUsageMapper = Inject()

    @override
    async def started(self, turn: Turn, step: int) -> None:
        """引擎只在准入和唯一计量行提交后发起上游请求。"""
        async with self.database.transaction():
            owner = await self.chat.check_running(turn)
            await self.usage.insert(
                AiUsageDO(
                    conversation_id=turn.conversation_id,
                    request_id=turn.request_id,
                    user_id=owner,
                    step=step,
                    provider_id=turn.provider_id,
                    model_id=turn.model_id,
                    state="started",
                    meter="unknown",
                )
            )

    @override
    async def finished(self, turn: Turn, step: int, usage: Usage) -> None:
        row = AiUsageDO
        async with self.chat.step_scope(), self.database.transaction():
            changed = await self.usage.update_by_condition(
                usage.model_dump(by_alias=False),
                row.conversation_id == turn.conversation_id,
                row.request_id == turn.request_id,
                row.user_id == self.chat.employee(),
                row.step == step,
                row.state == "started",
            )
            if changed != 1:
                raise ServiceException(Errors.REQUEST_CONFLICT)

    @staticmethod
    def _filters(req: UsageFilterReqVO):
        """数据范围由受管 Session 追加，员工和模型筛选只能收窄结果。"""
        row = AiUsageDO
        conditions = [row.create_time >= req.start_time, row.create_time < req.end_time]
        if req.user_id is not None:
            conditions.append(row.user_id == req.user_id)
        if req.model_id is not None:
            conditions.append(row.model_id == req.model_id)
        return conditions

    @override
    async def page(self, req: UsageQueryReqVO) -> PageResult[UsageRecordVO]:
        self.chat.employee()
        row = AiUsageDO
        stmt = (
            select(row).where(*self._filters(req)).order_by(row.create_time.desc(), row.id.desc())
        )
        async with self.database.transaction():
            result = await self.usage.paginate_query(stmt, req)
            page = result.convert(UsageRecordVO)
            started = [item.id for item in result.items if item.state == "started"]
            if started:
                msg = AiMessageDO
                # 删除对话仍保留计量，只取关联轮次的截止时间判定结果。
                with self.database.options(include_deleted=True):
                    expired = await self.usage.read_from_primary(
                        select(row.id)
                        .join(
                            msg,
                            (msg.conversation_id == row.conversation_id)
                            & (msg.request_id == row.request_id)
                            & (msg.user_id == row.user_id),
                        )
                        .where(
                            row.id.in_(started),
                            msg.role == "assistant",
                            msg.deadline_at <= await self.chat.now(),
                        )
                    )
                overdue = {str(identifier) for identifier in expired.scalars()}
                for item in page.items:
                    if item.id in overdue:
                        item.state = "unknown"
            return page

    @override
    async def model_names(self, ids: set[int]) -> dict[int, str]:
        rows = await self.usage.read_from_primary(
            select(AiModelDO.id, AiModelDO.name).where(AiModelDO.id.in_(ids))
        )
        return dict(rows.all())

    @staticmethod
    def _tokens(meter: str, column):
        # 未知调用没有计数。只有实际或估算的集合为空时，才返回该集合的总和 0。
        return func.coalesce(func.sum(case((AiUsageDO.meter == meter, column))), 0)

    @override
    async def summary(self, req: UsageFilterReqVO) -> UsageSummaryRespVO:
        self.chat.employee()
        row = AiUsageDO
        stmt = select(
            func.count(row.id).label("calls"),
            func.count(case((row.state == "failed", 1))).label("failed"),
            func.count(case((row.meter == "actual", 1))).label("actual_calls"),
            func.count(case((row.meter == "estimated", 1))).label("estimated_calls"),
            func.count(case((row.meter == "unknown", 1))).label("unknown_calls"),
            self._tokens("actual", row.input_tokens).label("actual_input"),
            self._tokens("actual", row.output_tokens).label("actual_output"),
            self._tokens("estimated", row.input_tokens).label("estimated_input"),
            self._tokens("estimated", row.output_tokens).label("estimated_output"),
        ).where(*self._filters(req))
        result = await self.usage.read_from_primary(stmt)
        return UsageSummaryRespVO.model_validate(result.one())
