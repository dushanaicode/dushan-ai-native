import pytest

pytestmark = pytest.mark.asyncio(loop_scope="module")
PREFIX = "/admin-api/infra/cache/monitor"


async def test_owner_can_list_db_keys_and_read_key_detail(admin_client):
    """Redis 监控页按 DB 浏览键与查看键详情，显式返回截断标记与游标，登录会话本身会在 default 中留下键。"""
    keys = (
        await admin_client.get(PREFIX + "/db-keys", params={"dbName": "default", "pattern": "*"})
    ).json()
    assert keys["code"] == 0, keys
    assert keys["data"]["keys"], keys
    assert isinstance(keys["data"]["truncated"], bool)
    assert isinstance(keys["data"]["cursor"], str)
    assert keys["data"]["limit"] == 5000
    first_key = keys["data"]["keys"][0]
    detail = (
        await admin_client.get(
            PREFIX + "/key-detail", params={"dbName": "default", "key": first_key}
        )
    ).json()
    assert detail["code"] == 0, detail
    assert detail["data"]["dbName"] == "default"
    assert detail["data"]["key"] == first_key
