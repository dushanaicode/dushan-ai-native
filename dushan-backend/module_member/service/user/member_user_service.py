from __future__ import annotations

from collections.abc import Collection
from datetime import datetime, timedelta
from typing import Protocol, runtime_checkable

from framework.common.page import PageResult
from module_member.controller.admin.user.vo.member_user_page_req_vo import MemberUserPageReqVO
from module_member.controller.admin.user.vo.member_user_simple_page_req_vo import (
    MemberUserSimplePageReqVO,
)
from module_member.controller.admin.user.vo.member_user_update_req_vo import MemberUserUpdateReqVO
from module_member.controller.app.user.vo.app_member_user_reset_password_req_vo import (
    AppMemberUserResetPasswordReqVO,
)
from module_member.controller.app.user.vo.app_member_user_update_mobile_req_vo import (
    AppMemberUserUpdateMobileReqVO,
)
from module_member.controller.app.user.vo.app_member_user_update_password_req_vo import (
    AppMemberUserUpdatePasswordReqVO,
)
from module_member.controller.app.user.vo.app_member_user_update_req_vo import (
    AppMemberUserUpdateReqVO,
)
from module_member.dal.dataobject.user.member_user_do import MemberUserDO

DELETION_COOLING_PERIOD = timedelta(days=7)


@runtime_checkable
class MemberUserService(Protocol):
    """会员用户业务接口。"""

    async def get_user(self, user_id: int) -> MemberUserDO | None:
        """按编号查询会员用户。"""
        ...

    async def get_user_list(self, ids: Collection[int]) -> list[MemberUserDO]:
        """按编号集合批量查询会员用户。"""
        ...

    async def get_user_by_mobile(self, mobile: str) -> MemberUserDO | None:
        """按手机号查询会员用户。"""
        ...

    async def get_user_list_by_nickname(self, nickname: str) -> list[MemberUserDO]:
        """按昵称模糊查询会员用户列表。"""
        ...

    async def get_user_page(self, page_req_vo: MemberUserPageReqVO) -> PageResult[MemberUserDO]:
        """分页查询会员用户。"""
        ...

    async def get_simple_user_page(
        self, page_req_vo: MemberUserSimplePageReqVO
    ) -> PageResult[MemberUserDO]:
        """按关键词分页查询会员精简选择列表。"""
        ...

    async def update_user(self, update_req_vo: MemberUserUpdateReqVO) -> None:
        """管理后台更新会员资料，禁用时递增凭据版本并吊销令牌。"""
        ...

    async def update_user_status(self, user_id: int, status: int) -> None:
        """管理后台仅更新会员状态，禁用时递增凭据版本并吊销令牌。"""
        ...

    async def update_user_profile(self, update_req_vo: MemberUserUpdateReqVO) -> None:
        """管理后台仅更新会员基础资料与分组，拒绝修改状态或标签。"""
        ...

    async def update_user_tags(self, user_id: int, tag_ids: Collection[int]) -> None:
        """管理后台仅更新会员标签集合，空集合表示显式清空。"""
        ...

    async def update_user_by_app(self, user_id: int, req_vo: AppMemberUserUpdateReqVO) -> None:
        """App 端修改会员本人基础资料（白名单字段）。"""
        ...

    async def update_user_mobile(
        self, user_id: int, req_vo: AppMemberUserUpdateMobileReqVO
    ) -> None:
        """App 端校验短信验证码后修改会员手机号并同步身份凭证。"""
        ...

    async def update_user_password(
        self, user_id: int, req_vo: AppMemberUserUpdatePasswordReqVO
    ) -> None:
        """App 端已登录会员改密，递增凭据版本并吊销全部活跃令牌。"""
        ...

    async def request_deletion(self, user_id: int, code: str) -> None:
        """用当前绑定手机确认注销申请并立即吊销所有会话。"""
        ...

    async def delete_due_users(self, now: datetime) -> tuple[int, int]:
        """逐人执行到期注销，返回成功数和失败数。"""
        ...

    async def clean_retained_records(self, now: datetime, batch_size: int) -> int:
        """按注销完成时间清理过期记录，返回实际删除的行数。"""
        ...

    async def reset_user_password(self, req_vo: AppMemberUserResetPasswordReqVO) -> None:
        """App 端公开重置密码，递增凭据版本并吊销全部活跃令牌。"""
        ...
