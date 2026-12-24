from framework.common.enums.log_level_enum import LogLevelEnum
from framework.common.exception.core.error_code import ErrorCode
from framework.common.exception.exceptions.base_business_exception import BaseBusinessException
from framework.starter_ai.definitions.constants.ai_error_codes import AiErrorCodes


class AiException(BaseBusinessException):
    """模型错误只向调用方提供受控码，不能据此自动重试。"""

    _system_error_codes = frozenset(
        {
            AiErrorCodes.PROTOCOL_UNAVAILABLE.code,
            AiErrorCodes.UPSTREAM_FAILED.code,
            AiErrorCodes.UPSTREAM_DENIED.code,
            AiErrorCodes.UPSTREAM_LIMITED.code,
            AiErrorCodes.UPSTREAM_REJECTED.code,
            AiErrorCodes.INVALID_STREAM.code,
            AiErrorCodes.TIMEOUT.code,
            AiErrorCodes.TOOL_FAILED.code,
            AiErrorCodes.ENGINE_UNAVAILABLE.code,
            AiErrorCodes.REGISTRATION_CONFLICT.code,
        }
    )

    def __init__(self, error_code: ErrorCode) -> None:
        self.log_level = (
            LogLevelEnum.ERROR if error_code.code in self._system_error_codes else LogLevelEnum.INFO
        )
        super().__init__(error_code)
