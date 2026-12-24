from collections.abc import Collection
from typing import override

from framework.starter_di.public import Inject, service
from module_member.api.point.dto.member_admin_point_update_req_dto import (
    MemberAdminPointUpdateReqDTO,
)
from module_member.api.point.dto.member_point_account_resp_dto import MemberPointAccountRespDTO
from module_member.api.point.dto.member_point_operate_req_dto import MemberPointOperateReqDTO
from module_member.api.point.member_point_api import MemberPointApi
from module_member.service.point.bo.member_point_operate_bo import MemberPointOperateBO
from module_member.service.point.member_point_account_service import MemberPointAccountService
from module_member.service.point.member_point_record_service import MemberPointRecordService


@service(interface=MemberPointApi)
class MemberPointApiImpl(MemberPointApi):
    """会员积分跨模块 API 实现。"""

    member_point_account_service: MemberPointAccountService = Inject()
    member_point_record_service: MemberPointRecordService = Inject()

    @override
    async def get_point_account(self, user_id: int) -> MemberPointAccountRespDTO | None:
        """查询会员积分账户 DTO。"""
        account = await self.member_point_account_service.get_point_account(user_id)
        if account is None:
            return None
        return MemberPointAccountRespDTO.model_validate(account)

    @override
    async def get_point_account_map(
        self, user_ids: Collection[int]
    ) -> dict[int, MemberPointAccountRespDTO]:
        """批量查询会员积分账户并按会员编号映射。"""
        accounts = await self.member_point_account_service.get_point_account_list(user_ids)
        return {
            account.user_id: MemberPointAccountRespDTO.model_validate(account)
            for account in accounts
        }

    @override
    async def add_point(self, req_dto: MemberPointOperateReqDTO) -> None:
        """委托积分账户服务增加积分。"""
        await self.member_point_account_service.add_point(
            MemberPointOperateBO(**req_dto.model_dump(by_alias=False))
        )

    @override
    async def reduce_point(self, req_dto: MemberPointOperateReqDTO) -> None:
        """委托积分账户服务扣减积分。"""
        await self.member_point_account_service.reduce_point(
            MemberPointOperateBO(**req_dto.model_dump(by_alias=False))
        )

    @override
    async def freeze_point(self, req_dto: MemberPointOperateReqDTO) -> None:
        """委托积分账户服务冻结积分。"""
        await self.member_point_account_service.freeze_point(
            MemberPointOperateBO(**req_dto.model_dump(by_alias=False))
        )

    @override
    async def unfreeze_point(self, req_dto: MemberPointOperateReqDTO) -> None:
        """委托积分账户服务解冻积分。"""
        await self.member_point_account_service.unfreeze_point(
            MemberPointOperateBO(**req_dto.model_dump(by_alias=False))
        )

    @override
    async def update_user_point_by_admin(self, req_dto: MemberAdminPointUpdateReqDTO) -> None:
        """委托积分记录服务按稳定业务键执行管理员调账。"""
        await self.member_point_record_service.create_admin_point_record(
            req_dto.user_id,
            req_dto.point,
            req_dto.biz_id,
            operator_id=req_dto.operator_id,
        )
