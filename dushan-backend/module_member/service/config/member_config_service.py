from typing import Protocol, runtime_checkable

from module_member.controller.admin.config.vo.member_config_save_req_vo import (
    MemberConfigSaveReqVO,
)
from module_member.dal.dataobject.config.member_config_do import MemberConfigDO


@runtime_checkable
class MemberConfigService(Protocol):
    """会员配置服务接口。"""

    async def save_config(
        self, save_req_vo: MemberConfigSaveReqVO, *, original: MemberConfigSaveReqVO | None = None
    ) -> None:
        """幂等保存会员配置。"""
        ...

    async def get_config(self) -> MemberConfigDO | None:
        """获取会员配置，未配置时返回 None。"""
        ...
