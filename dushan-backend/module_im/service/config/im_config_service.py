from typing import Protocol, runtime_checkable

from module_im.controller.admin.vo import ImConfigRespVO, ImConfigSaveReqVO


@runtime_checkable
class ImConfigService(Protocol):
    async def get_config(self) -> ImConfigRespVO: ...
    async def save_config(self, req: ImConfigSaveReqVO) -> None: ...
