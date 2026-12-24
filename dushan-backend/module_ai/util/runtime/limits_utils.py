import re

from pydantic import ValidationError

from framework.common.exception import ServiceException
from framework.starter_ai.public import Limits
from module_ai.definitions.constants.error_code_constants import ErrorCodeConstants as Errors


class LimitsUtils:
    @staticmethod
    def parse(values: dict[str, str]) -> Limits:
        """仅解码分类中的规范字符串，范围和跨键约束由引擎的同一份 Limits 执行。"""
        if values.keys() != {f"ai.{name}" for name in Limits.model_fields}:
            raise ServiceException(Errors.CONFIG_INVALID)

        fields = {}
        for key, raw in values.items():
            if not isinstance(raw, str):
                raise ServiceException(Errors.CONFIG_INVALID)
            name = key.removeprefix("ai.")
            if name == "enabled":
                if raw not in ("true", "false"):
                    raise ServiceException(Errors.CONFIG_INVALID)
                fields[name] = raw == "true"
            elif name == "mode":
                fields[name] = raw
            else:
                if not re.fullmatch(r"[1-9][0-9]{0,5}", raw):
                    raise ServiceException(Errors.CONFIG_INVALID)
                fields[name] = int(raw)
        try:
            return Limits.model_validate(fields)
        except ValidationError:
            raise ServiceException(Errors.CONFIG_INVALID) from None
