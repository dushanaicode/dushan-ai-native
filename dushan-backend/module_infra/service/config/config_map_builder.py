from __future__ import annotations

import json
from collections.abc import Sequence

from pydantic import JsonValue

from framework.common.exception import IllegalArgumentException
from module_infra.dal.dataobject.config.infra_config_data_do import InfraConfigDataDO


def require_config_key(config: InfraConfigDataDO) -> str:
    """校验持久化参数配置必须包含非空键名，不允许静默跳过损坏记录。"""
    if not isinstance(config.key, str) or not config.key.strip():
        raise IllegalArgumentException(msg="参数配置键不能为空")
    return config.key


def build_runtime_config_map(rows: Sequence[InfraConfigDataDO]) -> dict[str, JsonValue]:
    """将启用分类下的配置行装配为运行时配置键值映射。"""
    values: dict[str, JsonValue] = {}
    for row in rows:
        key = require_config_key(row)
        try:
            value = json.loads(row.value)
        except json.JSONDecodeError:
            value = row.value
        values[key] = value
    return values
