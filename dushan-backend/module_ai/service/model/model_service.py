from contextlib import AbstractAsyncContextManager
from typing import Protocol, runtime_checkable

from framework.common.page import PageResult
from framework.starter_ai.public import Limits, ModelTarget, Turn
from module_ai.controller.admin.model.vo.model_create_req_vo import ModelCreateReqVO
from module_ai.controller.admin.model.vo.model_page_req_vo import ModelPageReqVO
from module_ai.controller.admin.model.vo.model_resp_vo import ModelRespVO
from module_ai.controller.admin.model.vo.model_update_req_vo import ModelUpdateReqVO
from module_ai.controller.admin.provider.vo.version_status_req_vo import VersionStatusReqVO


@runtime_checkable
class ModelService(Protocol):
    async def load_limits(self) -> Limits: ...
    def open_model(self, turn: Turn) -> AbstractAsyncContextManager[ModelTarget]: ...
    async def page(self, req: ModelPageReqVO) -> PageResult[ModelRespVO]: ...
    async def create(self, req: ModelCreateReqVO) -> int: ...
    async def update(self, req: ModelUpdateReqVO) -> None: ...
    async def update_status(self, req: VersionStatusReqVO) -> None: ...
