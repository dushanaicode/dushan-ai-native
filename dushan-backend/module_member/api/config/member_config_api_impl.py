from typing import override

from framework.starter_di.public import Inject, service
from module_member.api.config.dto.member_config_resp_dto import MemberConfigRespDTO
from module_member.api.config.member_config_api import MemberConfigApi
from module_member.service.config.member_config_service import MemberConfigService


@service(interface=MemberConfigApi)
class MemberConfigApiImpl(MemberConfigApi):
    """会员配置跨模块 API 实现。"""

    member_config_service: MemberConfigService = Inject()

    @override
    async def get_config(self) -> MemberConfigRespDTO | None:
        """获取会员积分配置 DTO。"""
        config = await self.member_config_service.get_config()
        if config is None:
            return None
        return MemberConfigRespDTO.model_validate(config)
