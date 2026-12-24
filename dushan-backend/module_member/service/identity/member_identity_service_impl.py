from __future__ import annotations

from datetime import datetime, timezone
from typing import Any, override

from framework.common.exception import ServiceException
from framework.starter_database.public import (
    DatabaseErrorCodes,
    DatabaseException,
    transactional,
)
from framework.starter_di.public import Inject, service
from module_member.dal.dataobject.identity.member_identity_do import MemberIdentityDO
from module_member.dal.mapper.identity.member_identity_mapper import MemberIdentityMapper
from module_member.dal.mapper.user.member_user_mapper import MemberUserMapper
from module_member.definitions.constants.error_code_constants import ErrorCodeConstants
from module_member.definitions.enums.identity.member_identity_type_enum import (
    MemberIdentityTypeEnum,
)
from module_member.service.identity.bo.member_identity_bind_bo import MemberIdentityBindBO
from module_member.service.identity.bo.member_identity_query_bo import MemberIdentityQueryBO
from module_member.service.identity.bo.member_identity_unbind_bo import MemberIdentityUnbindBO
from module_member.service.identity.member_identity_service import MemberIdentityService


@service(interface=MemberIdentityService)
class MemberIdentityServiceImpl(MemberIdentityService):
    """会员身份凭证业务服务实现。"""

    member_identity_mapper: MemberIdentityMapper = Inject()
    member_user_mapper: MemberUserMapper = Inject()

    @override
    async def get_identity(self, query_bo: MemberIdentityQueryBO) -> MemberIdentityDO | None:
        """校验凭证类型后按类型与唯一标识查询有效凭证。"""
        self._validate_identity_type(query_bo.identity_type)
        return await self.member_identity_mapper.select_by_type_and_identifier(
            query_bo.identity_type, query_bo.identifier
        )

    @override
    async def get_user_id_by_identity(self, query_bo: MemberIdentityQueryBO) -> int | None:
        """按身份凭证反查归属会员编号。"""
        identity = await self.get_identity(query_bo)
        return None if identity is None else identity.user_id

    @override
    async def get_identity_list_by_user_id(self, user_id: int) -> list[MemberIdentityDO]:
        """查询指定会员的全部有效身份凭证。"""
        return await self.member_identity_mapper.select_list_by_user_id(user_id)

    @override
    @transactional
    async def bind_identity(self, bind_bo: MemberIdentityBindBO) -> MemberIdentityDO:
        """校验凭证类型、会员存在性与跨用户冲突后绑定凭证，并发唯一冲突经保存点回滚后锁定复核。"""
        return await self._bind_identity_in_tx(bind_bo)

    async def _bind_identity_in_tx(self, bind_bo: MemberIdentityBindBO) -> MemberIdentityDO:
        self._validate_identity_type(bind_bo.identity_type)
        await self._validate_user_exists(bind_bo.user_id)

        existing = await self.member_identity_mapper.select_by_type_and_identifier(
            bind_bo.identity_type, bind_bo.identifier
        )
        now = datetime.now(timezone.utc).replace(tzinfo=None)
        if existing is not None:
            return await self._reconcile_existing_identity(existing, bind_bo, now, cause=None)

        try:
            return await self.member_identity_mapper.insert_in_savepoint(
                MemberIdentityDO(
                    user_id=bind_bo.user_id,
                    identity_type=bind_bo.identity_type,
                    identifier=bind_bo.identifier,
                    verified=bind_bo.verified,
                    verified_time=now if bind_bo.verified else None,
                    extra=bind_bo.extra,
                )
            )
        except DatabaseException as error:
            if error.error_code is not DatabaseErrorCodes.UNIQUE_VIOLATION:
                raise
            # 保存点已回滚，当前事务在 MySQL/PostgreSQL 均保持健康；用行锁当前读查出最新已提交归属。
            existing = await self.member_identity_mapper.select_by_type_and_identifier_for_update(
                bind_bo.identity_type, bind_bo.identifier
            )
            if existing is None:
                raise
            return await self._reconcile_existing_identity(existing, bind_bo, now, cause=error)

    async def _reconcile_existing_identity(
        self,
        existing: MemberIdentityDO,
        bind_bo: MemberIdentityBindBO,
        now: datetime,
        *,
        cause: DatabaseException | None,
    ) -> MemberIdentityDO:
        if existing.user_id != bind_bo.user_id:
            if cause is not None:
                raise ServiceException(ErrorCodeConstants.IDENTITY_ALREADY_BOUND) from cause
            raise ServiceException(ErrorCodeConstants.IDENTITY_ALREADY_BOUND)
        updates: dict[str, Any] = {}
        if bind_bo.verified and not existing.verified:
            updates["verified"] = True
            updates["verified_time"] = now
        if bind_bo.extra is not None and bind_bo.extra != existing.extra:
            updates["extra"] = bind_bo.extra
        if updates:
            return await self.member_identity_mapper.update_by_id(
                MemberIdentityDO(id=existing.id, **updates)
            )
        return existing

    @override
    @transactional
    async def replace_user_identity(
        self,
        user_id: int,
        identity_type: int,
        identifier: str | None,
        *,
        verified: bool = True,
        extra: dict[str, Any] | None = None,
        identifier_prefix: str | None = None,
    ) -> MemberIdentityDO | None:
        """同事务替换指定会员同类型旧凭证，并发唯一冲突由内部保存点回滚并映射为 IDENTITY_ALREADY_BOUND。"""
        self._validate_identity_type(identity_type)
        await self._validate_user_exists(user_id)

        if identifier is not None:
            conflict = await self.member_identity_mapper.select_by_type_and_identifier(
                identity_type, identifier
            )
            if conflict is not None and conflict.user_id != user_id:
                raise ServiceException(ErrorCodeConstants.IDENTITY_ALREADY_BOUND)

        existing_list = await self.member_identity_mapper.select_list_by_user_id_and_type(
            user_id, identity_type
        )
        for item in existing_list:
            if identifier_prefix is not None and not item.identifier.startswith(identifier_prefix):
                continue
            if identifier is not None and item.identifier == identifier:
                continue
            await self.member_identity_mapper.soft_delete_by_id_and_user_id(item.id, user_id)

        if identifier is None:
            return None
        return await self._bind_identity_in_tx(
            MemberIdentityBindBO(
                user_id=user_id,
                identity_type=identity_type,
                identifier=identifier,
                verified=verified,
                extra=extra,
            )
        )

    @override
    @transactional
    async def unbind_identity(self, unbind_bo: MemberIdentityUnbindBO) -> None:
        """校验凭证存在且归属当前会员后软删除凭证。"""
        self._validate_identity_type(unbind_bo.identity_type)
        existing = await self.member_identity_mapper.select_by_type_and_identifier(
            unbind_bo.identity_type, unbind_bo.identifier
        )
        if existing is None:
            raise ServiceException(ErrorCodeConstants.IDENTITY_NOT_EXISTS)
        if existing.user_id != unbind_bo.user_id:
            raise ServiceException(ErrorCodeConstants.IDENTITY_USER_MISMATCH)
        await self.member_identity_mapper.soft_delete_by_id_and_user_id(
            existing.id, unbind_bo.user_id
        )

    @staticmethod
    def _validate_identity_type(identity_type: int) -> None:
        if MemberIdentityTypeEnum.get_by_code(identity_type) is None:
            raise ServiceException(ErrorCodeConstants.IDENTITY_TYPE_NOT_SUPPORT)

    async def _validate_user_exists(self, user_id: int) -> None:
        user = await self.member_user_mapper.select_by_id(user_id)
        if user is None:
            raise ServiceException(ErrorCodeConstants.USER_NOT_EXISTS)
