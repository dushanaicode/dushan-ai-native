from typing import Protocol, runtime_checkable

from module_member.controller.admin.signin.vo.config.member_sign_in_config_save_req_vo import (
    MemberSignInConfigSaveReqVO,
)
from module_member.dal.dataobject.signin.member_sign_in_config_do import MemberSignInConfigDO


@runtime_checkable
class MemberSignInConfigService(Protocol):
    """会员签到规则配置服务接口。"""

    async def create_sign_in_config(self, create_req_vo: MemberSignInConfigSaveReqVO) -> int:
        """新增签到天数规则并返回主键编号。"""
        ...

    async def update_sign_in_config(self, update_req_vo: MemberSignInConfigSaveReqVO) -> None:
        """更新签到天数规则。"""
        ...

    async def update_sign_in_config_status(self, config_id: int, status: int) -> None:
        """锁定并仅更新签到规则状态。"""
        ...

    async def delete_sign_in_config(self, config_id: int) -> None:
        """软删除指定签到规则。"""
        ...

    async def get_sign_in_config(self, config_id: int) -> MemberSignInConfigDO | None:
        """按编号查询签到规则。"""
        ...

    async def get_sign_in_config_list(
        self, status: int | None = None
    ) -> list[MemberSignInConfigDO]:
        """查询签到规则列表，按签到天数升序返回。"""
        ...
