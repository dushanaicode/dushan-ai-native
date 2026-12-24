from framework.common.schemas import BaseVO
from framework.starter_ai.public import Mode
from module_ai.controller.admin.chat.vo.model_option_resp_vo import ModelOptionRespVO


class OptionsRespVO(BaseVO):
    enabled: bool
    mode: Mode
    models: list[ModelOptionRespVO]
