import pytest

from framework.common.exception import ServiceException
from module_ai.definitions.constants.error_code_constants import ErrorCodeConstants as Errors
from module_ai.util.runtime.limits_utils import LimitsUtils

VALUES = {
    "ai.enabled": "false",
    "ai.mode": "read_only",
    "ai.max_steps": "6",
    "ai.max_tool_calls": "5",
    "ai.max_input_bytes": "49152",
    "ai.max_output_tokens": "1024",
    "ai.max_total_tokens": "65536",
    "ai.tool_limit": "5",
    "ai.result_bytes": "8192",
    "ai.turn_seconds": "90",
    "ai.tool_seconds": "10",
    "ai.confirm_seconds": "300",
}


@pytest.mark.parametrize("key", VALUES)
def test_missing_key_never_uses_initial_value(key):
    values = VALUES.copy()
    del values[key]
    with pytest.raises(ServiceException) as exc:
        LimitsUtils.parse(values)
    assert exc.value.error_code == Errors.CONFIG_INVALID


@pytest.mark.parametrize(
    "changes",
    [
        {"ai.enabled": "True"},
        {"ai.enabled": False},
        {"ai.mode": "write"},
        {"ai.mode": None},
        {"ai.unknown": "1"},
        {"ai.turn_seconds": 90},
        {"ai.tool_limit": "8.0"},
        {"ai.max_steps": "06"},
        {"ai.max_steps": "+6"},
        {"ai.max_steps": "13"},
        {"ai.max_tool_calls": "0"},
        {"ai.max_input_bytes": "4095"},
        {"ai.max_output_tokens": "8193"},
        {"ai.max_total_tokens": "524289"},
        {"ai.tool_limit": "9"},
        {"ai.result_bytes": "511"},
        {"ai.turn_seconds": "301"},
        {"ai.tool_seconds": "31"},
        {"ai.confirm_seconds": "29"},
        {"ai.max_steps": "9" * 5000},
        {"ai.turn_seconds": "10"},
        {"ai.max_input_bytes": "8192"},
        {"ai.max_output_tokens": "4096", "ai.max_total_tokens": "4096"},
    ],
)
def test_reject_invalid_group(changes):
    with pytest.raises(ServiceException) as exc:
        LimitsUtils.parse(VALUES | changes)
    assert exc.value.error_code == Errors.CONFIG_INVALID


def test_limits_reloaded_and_false_preserved():
    assert LimitsUtils.parse(VALUES).enabled is False
    current = LimitsUtils.parse(
        VALUES | {"ai.enabled": "true", "ai.mode": "read_write", "ai.max_steps": "1"}
    )
    assert current.enabled and current.mode == "read_write" and current.max_steps == 1
