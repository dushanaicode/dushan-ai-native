from typing import override

from sqlalchemy import select

from framework.common.enums import UserTypeEnum
from framework.starter_database.public import SessionProvider
from framework.starter_di.public import Inject, service
from module_system.api.retention.system_retention_api import SystemRetentionApi
from module_system.dal.dataobject.social.social_user_bind_do import SocialUserBindDO
from module_system.dal.dataobject.social.social_user_do import SocialUserDO
from module_system.dal.mapper.logger.login_log_mapper import LoginLogMapper
from module_system.dal.mapper.notification.notice_message_mapper import NoticeMessageMapper
from module_system.dal.mapper.oauth2.oauth2_access_token_mapper import OAuth2AccessTokenMapper
from module_system.dal.mapper.oauth2.oauth2_approve_mapper import OAuth2ApproveMapper
from module_system.dal.mapper.oauth2.oauth2_code_mapper import OAuth2CodeMapper
from module_system.dal.mapper.oauth2.oauth2_refresh_token_mapper import OAuth2RefreshTokenMapper
from module_system.dal.mapper.sms.sms_code_mapper import SmsCodeMapper
from module_system.dal.mapper.sms.sms_log_mapper import SmsLogMapper
from module_system.dal.mapper.social.social_user_bind_mapper import SocialUserBindMapper
from module_system.dal.mapper.social.social_user_mapper import SocialUserMapper


@service(interface=SystemRetentionApi)
class SystemRetentionApiImpl(SystemRetentionApi):
    database: SessionProvider = Inject()
    login_logs: LoginLogMapper = Inject()
    sms_codes: SmsCodeMapper = Inject()
    sms_logs: SmsLogMapper = Inject()
    access_tokens: OAuth2AccessTokenMapper = Inject()
    refresh_tokens: OAuth2RefreshTokenMapper = Inject()
    codes: OAuth2CodeMapper = Inject()
    approvals: OAuth2ApproveMapper = Inject()
    messages: NoticeMessageMapper = Inject()
    bindings: SocialUserBindMapper = Inject()
    social_users: SocialUserMapper = Inject()

    @override
    async def purge_member_records(self, user_ids: list[int], batch_size: int) -> int:
        """按会员域和旧编号清理。先删除引用刷新令牌的访问令牌，含已撤销和轮换历史。"""
        count = 0
        for mapper in (
            self.login_logs,
            self.sms_codes,
            self.sms_logs,
            self.access_tokens,
            self.refresh_tokens,
            self.codes,
            self.approvals,
            self.messages,
        ):
            conditions = [
                mapper.model.user_type == UserTypeEnum.MEMBER.code,
                mapper.model.user_id.in_(user_ids),
            ]
            if mapper in (self.access_tokens, self.refresh_tokens):
                conditions.append(mapper.model.domain == "member")
            count += await mapper.purge_in_batches_by_condition(*conditions, limit=batch_size)

        # 注销时绑定已软删。每批在同一事务中移除旧绑定并检查所有域的剩余引用。
        with self.database.options(include_deleted=True):
            while True:
                async with self.database.transaction():
                    rows = (
                        await self.bindings.execute(
                            select(SocialUserBindDO.id, SocialUserBindDO.social_user_id)
                            .where(
                                SocialUserBindDO.user_type == UserTypeEnum.MEMBER.code,
                                SocialUserBindDO.user_id.in_(user_ids),
                            )
                            .order_by(SocialUserBindDO.id)
                            .limit(batch_size)
                            .with_for_update()
                        )
                    ).all()
                    if not rows:
                        return count
                    count += await self.bindings.purge_by_condition(
                        SocialUserBindDO.id.in_([row.id for row in rows])
                    )
                    count += await self.social_users.purge_by_condition(
                        SocialUserDO.id.in_([row.social_user_id for row in rows]),
                        ~select(SocialUserBindDO.id)
                        .where(SocialUserBindDO.social_user_id == SocialUserDO.id)
                        .exists(),
                    )
                if len(rows) < batch_size:
                    return count
