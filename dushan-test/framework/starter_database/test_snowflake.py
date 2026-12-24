from concurrent.futures import ThreadPoolExecutor
from itertools import pairwise

import pytest

from framework.starter_database.id.snowflake_utils import (
    MAX_SEQUENCE,
    SNOWFLAKE_EPOCH_MS,
    SnowflakeUtils,
)

pytestmark = pytest.mark.unit


@pytest.mark.parametrize("value", [True, -1, 1024, 1.5, "1"])
def test_snowflake_machine_number_is_explicit_and_strict(value):
    with pytest.raises(ValueError):
        SnowflakeUtils(value)


def test_snowflake_thread_safety_and_decoding():
    generator = SnowflakeUtils(23)
    with ThreadPoolExecutor(max_workers=4) as executor:
        values = list(executor.map(lambda _: generator.get_id(), range(100)))
    assert len(set(values)) == 100
    parsed = generator.parse_id(values[0])
    assert parsed["machine_id"] == 23
    assert parsed["datetime"].utcoffset().total_seconds() == 0
    assert generator.batch_ids(0) == []


def test_clock_rollback_sequence_rollover_and_epoch_limit(monkeypatch):
    generator = SnowflakeUtils(1)
    start = SNOWFLAKE_EPOCH_MS + 10_000
    now = start
    monkeypatch.setattr(generator, "_current_timestamp_ms", lambda: now)

    values = [generator.get_id()]
    now = start - 1900
    values.extend(generator.batch_ids(MAX_SEQUENCE + 2))
    assert all(previous < current for previous, current in pairwise(values))
    assert generator.parse_id(values[MAX_SEQUENCE])["timestamp_ms"] == start
    rollover = generator.parse_id(values[MAX_SEQUENCE + 1])
    assert rollover["timestamp_ms"] == start + 1
    assert rollover["sequence"] == 0

    now = start + 1 - 5000
    at_limit = generator.get_id()
    assert at_limit > values[-1]
    now -= 1
    with pytest.raises(RuntimeError, match="系统时钟回退超过 5 秒"):
        generator.get_id()
    now = start + 1
    assert generator.get_id() == at_limit + 1

    now = SNOWFLAKE_EPOCH_MS + (1 << 41) - 1
    generator.batch_ids(MAX_SEQUENCE + 1)
    with pytest.raises(RuntimeError, match="纪元"):
        generator.get_id()
