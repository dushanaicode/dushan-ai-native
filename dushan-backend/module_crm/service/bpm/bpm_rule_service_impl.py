from pydantic import ValidationError

from framework.common.exception import ServiceException
from framework.starter_database.public import transactional
from framework.starter_di.public import Inject, service
from module_crm.controller.admin.bpm.vo.bpm_vo import RuleVO
from module_crm.dal.dataobject.bpm.bpm_rule_do import BpmRuleDO
from module_crm.dal.mapper.bpm.bpm_rule_mapper import BpmRuleMapper
from module_crm.definitions.constants.error_code_constants import ErrorCodeConstants as Errors
from module_crm.service.bpm.bpm_access_service import COPY, HANDLE, RULE, UPDATE, BpmAccessService
from module_crm.service.bpm.bpm_rule_service import BpmRuleService
from module_crm.service.bpm.contracts import BIZ_TYPE


@service(interface=BpmRuleService)
class BpmRuleServiceImpl(BpmRuleService):
    rules: BpmRuleMapper = Inject()
    access: BpmAccessService = Inject()

    @staticmethod
    def _validate(rule: RuleVO) -> None:
        first, second, cc = rule.first_user_ids, rule.second_user_ids, rule.cc_user_ids
        if (rule.threshold_fen is not None) != bool(second) or (
            not first and (rule.enabled or second or cc)
        ):
            raise ServiceException(Errors.RULE_INVALID)
        ids = first + second + cc
        if len(ids) != len(set(ids)):
            raise ServiceException(Errors.PARTICIPANT_INVALID)

    async def load(self, *, lock: bool) -> RuleVO:
        rows = await self.rules.load(BIZ_TYPE, lock=lock)
        if len(rows) != 1:
            raise ServiceException(Errors.RULE_INVALID)
        row = rows[0]
        try:
            rule = RuleVO.model_validate(
                dict(
                    bizType=row.biz_type,
                    version=row.version,
                    enabled=row.enabled,
                    firstUserIds=row.first_user_ids,
                    thresholdFen=row.threshold_fen,
                    secondUserIds=row.second_user_ids,
                    ccUserIds=row.cc_user_ids,
                )
            )
            self._validate(rule)
        except (ValidationError, ServiceException):
            raise ServiceException(Errors.RULE_INVALID) from None
        return rule

    async def get(self) -> RuleVO:
        await self.access.require(RULE)
        return await self.load(lock=False)

    async def update(self, req: RuleVO) -> RuleVO:
        revision = await self.access.revision()
        await self.access.require(UPDATE)
        return await self._save(req, revision)

    @transactional
    async def _save(self, req: RuleVO, revision: int) -> RuleVO:
        old = await self.load(lock=True)
        if await self.access.revision() != revision:
            raise ServiceException(Errors.AUTH_CHANGED)
        await self.access.require(UPDATE)
        if old.version != req.version:
            raise ServiceException(Errors.RULE_CHANGED)
        self._validate(req)
        if req.enabled:
            await self.access.validate(req.first_user_ids + req.second_user_ids, HANDLE)
            await self.access.validate(req.cc_user_ids, COPY)
        values = req.model_dump(mode="json", by_alias=False, exclude={"biz_type"})
        values["version"] += 1
        if (
            await self.rules.update_by_condition(
                values, BpmRuleDO.biz_type == BIZ_TYPE, BpmRuleDO.version == old.version
            )
            != 1
        ):
            raise ServiceException(Errors.RULE_CHANGED)
        saved = await self.load(lock=True)
        await self.access.verify(revision)
        return saved
