"""在模块独立的 MySQL 库中核对展示、SQL 过滤、分页和编辑原值。"""

import pytest

pytestmark = pytest.mark.asyncio(loop_scope="module")


@pytest.fixture(scope="module", autouse=True)
def changed_records(system_database):
    # 模拟管理员沿用预置标识和中文名、仅改尾部空格，以及直接起英文名。
    connection = system_database[2]
    with connection.cursor() as cursor:
        cursor.execute("UPDATE system_menu SET creator='123' WHERE permission='system:user:export'")
        cursor.execute(
            "UPDATE system_menu SET name='用户导入 ' WHERE permission='system:user:import'"
        )
        cursor.execute("UPDATE system_dict_type SET creator='123' WHERE type='system_user_sex'")
        cursor.execute(
            "UPDATE system_dict_type SET name='Custom alerts' WHERE type='system_announcement_status'"
        )
        cursor.execute(
            "UPDATE system_dict_data SET creator='123' WHERE dict_type='system_user_sex' AND value='1'"
        )
        cursor.execute(
            "UPDATE system_dict_data SET label='女 ' WHERE dict_type='system_user_sex' AND value='2'"
        )
        cursor.execute("UPDATE system_dict_data SET sort=1 WHERE dict_type='common_status'")
    connection.commit()


async def query(client, path, lang="en-US", **params):
    response = await client.get(
        "/admin-api/system/" + path, params=params, headers={"Accept-Language": lang}
    )
    body = response.json()
    assert body["code"] == 0, body
    return body["data"]


async def test_menu_search_display_and_edit_names(admin_client):
    menus = await query(admin_client, "permission/menu/list", name="sErS")
    names = {menu["name"] for menu in menus}
    assert {"Users", "View Users"} <= names
    assert not {"Export Users", "Import Users", "用户导出", "用户导入 "} & names
    raw = await query(admin_client, "permission/menu/list", name="用户")
    assert {"Users", "用户导出", "用户导入 "} <= {menu["name"] for menu in raw}
    user_id = next(menu["id"] for menu in menus if menu["name"] == "Users")
    edit = await query(admin_client, "permission/menu/get", id=user_id)
    assert edit["name"] == "用户管理"
    zh = await query(admin_client, "permission/menu/list", "zh-CN", name="用户")
    assert {"用户管理", "用户导出", "用户导入 "} <= {menu["name"] for menu in zh}
    assert not await query(admin_client, "permission/menu/list", "zh-CN", name="Users")


async def test_label_search_before_pagination_and_edit(admin_client):
    path = "dict/data/page"
    filters = {"dictType": "common_status", "label": "bLeD", "pageSize": 1}
    first, second = [await query(admin_client, path, page=n, **filters) for n in (1, 2)]
    assert first["total"] == second["total"] == 2
    rows = [first["items"][0], second["items"][0]]
    assert {row["label"] for row in rows} == {"Enabled", "Disabled"}
    enabled = await query(admin_client, path, dictType="common_status", label="Enabled")
    assert enabled["total"] == 1
    edit = await query(admin_client, "dict/data/get", id=enabled["items"][0]["id"])
    assert edit["label"] == "开启"
    zh = await query(admin_client, path, "zh-CN", dictType="common_status", label="开")
    assert zh["total"] == 1 and zh["items"][0]["label"] == "开启"
    assert (await query(admin_client, path, "zh-CN", **filters))["total"] == 0
    assert (await query(admin_client, path, dictType="system_user_sex", label="male"))["total"] == 0
    custom = await query(admin_client, path, dictType="system_user_sex")
    assert {"男", "女 "} <= {row["label"] for row in custom["items"]}

    # 用户自建英文项和预置译名同时命中，状态过滤仍应作用于整个 OR 条件。
    created = await admin_client.post(
        "/admin-api/system/dict/data/create",
        json={
            "dictType": "common_status",
            "label": "Enabled locally",
            "value": "custom",
            "sort": 3,
            "status": 0,
        },
    )
    assert created.json()["code"] == 0
    both = await query(admin_client, path, dictType="common_status", label="Enabled")
    assert both["total"] == 2
    assert {item["label"] for item in both["items"]} == {"Enabled", "Enabled locally"}
    disabled = await query(admin_client, path, dictType="common_status", label="Enabled", status=0)
    assert disabled["total"] == 1 and disabled["items"][0]["label"] == "Enabled locally"


async def test_type_search_simple_list_and_edit(admin_client):
    path = "dict/type/page"
    simple = await query(admin_client, "dict/type/simple-list")
    names = {row["type"]: row["name"] for row in simple}
    assert names["common_status"] == "Status"
    assert names["system_user_sex"] == "用户性别"
    assert names["system_announcement_status"] == "Custom alerts"
    expected = {code for code, name in names.items() if "status" in name.lower()}
    assert len(expected) > 2
    found = []
    for n in range(1, len(expected) + 1):
        page = await query(admin_client, path, name="sTaTu", page=n, pageSize=1)
        assert page["total"] == len(expected)
        found.extend(page["items"])
    assert len(found) == len(expected)
    assert {row["type"] for row in found} == expected
    row = next(row for row in found if row["type"] == "common_status")
    assert row["name"] == "Status"
    edit = await query(admin_client, "dict/type/get", id=row["id"])
    assert edit["name"] == "系统状态"
    assert row["remark"] == edit["remark"] == "通用 - 系统开关状态"
    zh = await query(admin_client, path, "zh-CN", name="系统状态")
    assert zh["total"] == 1 and zh["items"][0]["name"] == "系统状态"
    assert (await query(admin_client, path, "zh-CN", name="Status"))["total"] == 0
    assert (await query(admin_client, path, name="Gender"))["total"] == 0
    assert (await query(admin_client, path, name="alerts"))["items"][0]["name"] == "Custom alerts"
