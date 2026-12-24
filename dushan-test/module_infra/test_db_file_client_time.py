from datetime import datetime, timezone
from types import SimpleNamespace
from unittest.mock import AsyncMock, Mock

import pytest

from module_infra.framework.file.core.client.db.db_file_client import DBFileClient

pytestmark = pytest.mark.unit


async def test_db_file_client_list_objects_outputs_utc_offset():
    """数据库存储列举文件时，为无时区创建时间补上 UTC 偏移并输出带 +00:00 的 ISO 字符串。"""
    result = Mock()
    result.all.return_value = [
        ("docs/naive.txt", 12, datetime(2026, 12, 6, 10, 53, 52)),
        ("docs/aware.txt", 34, datetime(2026, 12, 6, 11, 0, 0, tzinfo=timezone.utc)),
    ]
    mapper = SimpleNamespace(read=AsyncMock(return_value=result))
    client = DBFileClient(
        identifier=1,
        config=SimpleNamespace(domain="http://testserver"),
        mapper=mapper,
    )

    listed = await client.list_objects(prefix="docs/")

    assert listed["files"] == [
        {
            "key": "docs/naive.txt",
            "name": "naive.txt",
            "size": 12,
            "lastModified": "2026-12-06T10:53:52+00:00",
        },
        {
            "key": "docs/aware.txt",
            "name": "aware.txt",
            "size": 34,
            "lastModified": "2026-12-06T11:00:00+00:00",
        },
    ]
