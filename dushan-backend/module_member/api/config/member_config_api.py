from typing import Protocol, runtime_checkable

from module_member.api.config.dto.member_config_resp_dto import MemberConfigRespDTO


@runtime_checkable
class MemberConfigApi(Protocol):
    """会员配置跨模块 API 接口。"""

    async def get_config(self) -> MemberConfigRespDTO | None:
        """获取会员积分配置，未配置时返回 None。"""
        ...
