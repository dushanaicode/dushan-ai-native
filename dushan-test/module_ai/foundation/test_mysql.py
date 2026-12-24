import os
from pathlib import Path

import pymysql
import pytest

from fixtures.resource_ownership import owned_mysql_database
from module_ai.util.runtime.limits_utils import LimitsUtils


def test_mysql_install_and_reseed():
    if "DUSHAN_SYSTEM_RESOURCES" not in os.environ:
        pytest.skip("需要本轮受管 MySQL 清单")
    root = Path(__file__).resolve().parents[3]
    sql = root / "dushan-backend/sql/mysql"
    seeds = sorted((sql / "ai").glob("0[123]_*.sql"))
    scripts = [
        sql / "system/00_module_system.sql",
        sql / "infra/00_module_infra.sql",
        sql / "ai/00_module_ai.sql",
        *seeds,
        *seeds,
    ]
    with owned_mysql_database(
        resource_value=os.environ["DUSHAN_SYSTEM_RESOURCES"],
        default_prefix="ai_",
        purpose="module_ai",
        repo_root=root,
        sql_files=scripts,
    ) as database:
        with database[2].cursor() as cursor:
            check_initial_state(cursor)


def check_initial_state(cursor):
    cursor.execute("SELECT scope_code, version, grants_json FROM ai_tool_policy")
    assert cursor.fetchall() == (("admin", 1, "[]"),)
    cursor.execute(
        "SELECT `key`, value FROM infra_config_data WHERE type_id=10900000020001 AND visible=0"
    )
    limits = LimitsUtils.parse(dict(cursor.fetchall()))
    assert limits.enabled and limits.mode == "read_only"
    assert (limits.max_steps, limits.max_tool_calls) == (10, 9)
    for table, column, size in [
        ("system_dict_type", "type", 6),
        ("system_dict_data", "dict_type", 26),
    ]:
        cursor.execute(f"SELECT count(*) FROM {table} WHERE LEFT({column},3)='ai_'")
        assert cursor.fetchone()[0] == size
    cursor.execute(
        "SELECT COUNT(*), SUM(data_permission) FROM system_menu "
        "WHERE id BETWEEN 10000000900001 AND 10000000900402"
    )
    assert cursor.fetchone() == (19, 1)
    for statement, number in [
        ("UPDATE ai_tool_policy SET version=0", 3819),
        ("UPDATE ai_tool_policy SET scope_code='other'", 3819),
        (
            "INSERT INTO ai_model (provider_id,remote_name,remote_hash,name,context_tokens,"
            "output_tokens,status,version,creator,create_time,updater,update_time,deleted) "
            "VALUES (99,'X','x','X',4096,64,0,1,'test',NOW(),'test',NOW(),0)",
            1452,
        ),
    ]:
        with pytest.raises(pymysql.MySQLError) as caught:
            cursor.execute(statement)
        assert caught.value.args[0] == number


@pytest.fixture
async def admin_ai(tmp_path):
    import base64
    import json
    import secrets

    import bcrypt
    import yaml
    from httpx import ASGITransport, AsyncClient

    from fixtures.config_factory import ConfigFactory
    from fixtures.database_fixtures import bind_application_database, owned_mysql_checkout
    from server.starter_server import StarterServer

    if "DUSHAN_SYSTEM_RESOURCES" not in os.environ:
        pytest.skip("需要本轮独立 MySQL/Redis 资源清单")
    root = Path(__file__).resolve().parents[3]
    files = [
        p
        for mod in ("system", "infra", "member", "product", "ai")
        for p in sorted((root / "dushan-backend/sql/mysql" / mod).glob("*.sql"))
    ]
    with owned_mysql_database(
        resource_value=os.environ["DUSHAN_SYSTEM_RESOURCES"],
        default_prefix="ai_",
        purpose="module_ai",
        repo_root=root,
        sql_files=files,
        include_redis_db=0,
    ) as (resources, name, connection):
        password = "Aa9!" + secrets.token_urlsafe(10)
        with connection.cursor() as cursor:
            cursor.execute(
                "UPDATE system_users SET password=%s,must_change_password=0,status=1 WHERE id=10100000010001 AND password='!UNINITIALIZED!'",
                (bcrypt.hashpw(password.encode(), bcrypt.gensalt()).decode(),),
            )
            cursor.execute(
                "UPDATE system_oauth2_client SET secret=%s,status=1 WHERE client_id='default' AND status=0",
                (secrets.token_hex(30),),
            )
            cursor.execute("UPDATE infra_config_data SET value='read_write' WHERE `key`='ai.mode'")
            cursor.execute("SELECT id FROM ai_tool_policy WHERE scope_code='admin'")
            policy_id = cursor.fetchone()[0]
        connection.commit()
        values = ConfigFactory.values()
        values["modules"]["enabled"] = ["framework", "system", "infra", "member", "product", "ai"]
        values["log"].update(enable_file_overall=False, console_level="WARNING")
        values["expression"]["enabled"] = True
        models = values["config"]["models"]
        models["database"].update(
            enabled=True,
            dynamic_enabled=True,
            health_check_enabled=False,
            id_strategy="snowflake",
            snowflake_machine_id=923,
            sources=[
                dict(
                    name="primary",
                    role="primary",
                    url=f"mysql+aiomysql://root@127.0.0.1:{resources['mysql_port']}/{name}?charset=utf8mb4",
                    weight=1,
                    pool=None,
                    tls=None,
                )
            ],
        )
        models["cache"].update(enabled=True, host="127.0.0.1", port=resources["redis_port"])
        models["security"].update(enabled=True, bizlog_enabled=True)
        models["data_permission"].update(enabled=True)
        models["protection"].update(enabled=True)
        models["system"].update(
            workload_credential=secrets.token_hex(32),
            message_signing_key=secrets.token_hex(32),
            sms_callback_token=secrets.token_hex(32),
            refresh_cookie_secure=False,
            allowed_origins=["http://testserver"],
        )
        models["member_auth"].update(refresh_cookie_secure=False)
        models["ai"].update(enabled=True, private_origins=["http://10.0.0.1:45495"])
        (tmp_path / "application.yaml").write_text(
            yaml.safe_dump(values, allow_unicode=True), encoding="utf-8"
        )
        app = StarterServer.create_app(
            base_dir=tmp_path,
            app_env="dev",
            environ={
                "NATIVE_AI_ACTIVE_KID": "test",
                "NATIVE_AI_MASTER_KEYS": json.dumps(
                    {"test": base64.b64encode(secrets.token_bytes(32)).decode()}
                ),
            },
        )
        bind_application_database(app, owned_mysql_checkout(resources, name))
        async with (
            app.router.lifespan_context(app),
            AsyncClient(transport=ASGITransport(app=app), base_url="http://testserver") as client,
        ):
            result = (
                await client.post(
                    "/admin-api/system/auth/login", json={"username": "admin", "password": password}
                )
            ).json()
            assert result["code"] == 0
            client.headers["Authorization"] = "Bearer " + result["data"]["accessToken"]
            yield client, connection, policy_id


async def test_real_policy_log_uses_policy_id_and_route_name(admin_ai):
    client, connection, policy_id = admin_ai
    result = (await client.get("/admin-api/ai/tool/list")).json()
    assert result["code"] == 0
    catalog = result["data"]
    post = next(
        r for r in catalog["routes"] if r["routeKey"] == "GET /admin-api/system/dept/post/page"
    )
    grant = dict(
        routeKey=post["routeKey"],
        definitionHash=post["definitionHash"],
        resultFields=post["initialFields"],
    )
    response = await client.put(
        "/admin-api/ai/tool/update",
        json=dict(
            version=catalog["version"],
            catalogHash=catalog["catalogHash"],
            grants=[grant],
            acknowledged=[],
        ),
    )
    assert response.json()["code"] == 0
    with connection.cursor() as cursor:
        cursor.execute(
            "SELECT biz_id,action FROM system_operate_log WHERE type='AI 接口授权' AND sub_type='保存'"
        )
        (row,) = cursor.fetchall()
        assert row[0] == policy_id != 0
        assert post["summary"] in row[1] and "新增" in row[1]


async def test_read_preview_and_approve_business_records(admin_ai, monkeypatch):
    """只替换模型输出。登录、工具授权、读取、预览、批准、写入和回查均走真实管理接口。"""
    import json
    import secrets
    from uuid import uuid4

    from framework.starter_ai.provider.chat_completions_provider import ChatCompletionsProvider
    from framework.starter_ai.public import FinishChunk, TextChunk, ToolDeltaChunk

    client, connection, _ = admin_ai

    async def api(method, path, **kwargs):
        response = await client.request(method, "/admin-api/" + path, **kwargs)
        result = response.json()
        assert result["code"] == 0, (path, result["code"])
        return result["data"]

    provider = await api(
        "POST",
        "ai/provider/create",
        json=dict(
            code="test",
            name="测试",
            protocol="chat_completions",
            baseUrl="http://10.0.0.1:45495",
            apiKey=secrets.token_hex(24),
        ),
    )
    await api("PUT", "ai/provider/update-status", json=dict(id=provider, version=1, status=1))
    model = await api(
        "POST",
        "ai/model/create",
        json=dict(
            providerId=provider,
            remoteName="test",
            name="测试",
            contextTokens=32768,
            outputTokens=512,
        ),
    )
    await api("PUT", "ai/model/update-status", json=dict(id=model, version=1, status=1))
    catalog = await api("GET", "ai/tool/list")
    paths = {
        "member/segment/get",
        "member/segment/update",
        "member/segment/user-page",
        "member/segment/update-status",
        "product/property/page",
        "product/property/update",
        "member/tag/list",
        "member/user/get",
        "member/user/update",
        "member/user/update-point",
        "system/user/profile/get",
        "system/user/profile/update",
        "system/permission/list-user-roles",
        "system/permission/role/simple-list",
        "system/permission/assign-user-role",
    }
    selected = [r for r in catalog["routes"] if r["path"].removeprefix("/admin-api/") in paths]
    assert len(selected) == len(paths)
    await api(
        "PUT",
        "ai/tool/update",
        json=dict(
            version=catalog["version"],
            catalogHash=catalog["catalogHash"],
            grants=[
                dict(
                    routeKey=r["routeKey"],
                    definitionHash=r["definitionHash"],
                    resultFields=r["initialFields"],
                )
                for r in selected
            ],
            acknowledged=[r["routeKey"] for r in selected if r["advice"] == "not_recommended"],
        ),
    )
    observed = {}

    async def propose(text, steps, refusal=None):
        conversation = await api(
            "POST", "ai/chat/create", json=dict(modelId=model, requestId=uuid4().hex)
        )
        observed.clear()

        async def script(self, target, request):
            previous = request.messages[-1]
            if previous.role == "tool":
                result = json.loads(previous.content)
                if "code" in result:
                    assert result["code"] == refusal, result["code"]
                    observed["refusal"] = result["code"]
                    yield TextChunk(kind="text", text="请先核对原记录。")
                    yield FinishChunk(kind="finish", reason="stop")
                    return
                if "data" in result:
                    observed[steps[len(observed)][0]] = result
            path, arguments = steps[len(observed)]
            if previous.role == "tool" and "matches" in result:
                name = result["matches"][0]["name"]
                args = arguments(observed) if callable(arguments) else arguments
            else:
                name = "search_tools"
                args = {"query": "/admin-api/" + path}
            yield ToolDeltaChunk(
                kind="tool_delta",
                index=0,
                call_id=uuid4().hex,
                name=name,
                arguments_delta=json.dumps(args, ensure_ascii=False),
            )
            yield FinishChunk(kind="finish", reason="tool_calls")

        monkeypatch.setattr(ChatCompletionsProvider, "stream", script)
        key = dict(conversationId=conversation, requestId=uuid4().hex)
        response = await client.post("/admin-api/ai/chat/stream", json=dict(**key, text=text))
        frames = [
            json.loads(line[6:]) for line in response.text.splitlines() if line.startswith("data: ")
        ]
        assert frames, response.status_code
        end = frames[-1]
        assert end["type"] == ("waiting" if refusal is None else "done"), (
            end["type"],
            end["data"].get("code"),
            list(observed),
        )
        turn = await api("GET", "ai/chat/turn", params=key)
        if refusal is not None:
            assert observed["refusal"] == refusal and turn["action"] is None
            return None
        proposal = end["data"]
        for field in ("targets", "preview", "caution"):
            assert proposal[field] == turn["action"][field]
        return proposal

    async def approve(proposal):
        receipt = await api(
            "POST",
            "ai/chat/confirm",
            json=dict(id=proposal["id"], argumentHash=proposal["argumentHash"], decision="approve"),
        )
        assert receipt["state"] == "succeeded", receipt["errorCode"]
        assert (
            receipt["preview"] == proposal["preview"] and receipt["caution"] == proposal["caution"]
        )

    rule = dict(
        logicalOperator="and",
        conditions=[dict(field="point", operator="gte", value=300)],
        groups=[],
    )
    segment = await api(
        "POST", "member/segment/create", json=dict(name="华东客户", status=0, ruleExpression=rule)
    )
    other = await api(
        "POST", "member/segment/create", json=dict(name="活跃客户", status=1, ruleExpression=rule)
    )
    tags = [
        await api("POST", "member/tag/create", json=dict(name=name)) for name in ("重点", "新人")
    ]
    with connection.cursor() as cursor:
        cursor.executemany(
            "INSERT INTO member_user(id,nickname,status,credential_revision,point,tag_ids,experience,creator,create_time,updater,update_time,deleted) "
            "VALUES(%s,%s,1,1,%s,%s,0,'system',UTC_TIMESTAMP(),'system',UTC_TIMESTAMP(),0)",
            [(segment, "渡山", 300, json.dumps(tags)), (other, "渡山一号", 0, "[]")],
        )
    connection.commit()
    proposal = await propose(
        "启用华东客户分群",
        [
            ("member/segment/get", {"query": {"id": segment}}),
            ("member/segment/user-page", {"query": dict(id=other, page=1, pageSize=10)}),
            ("member/segment/update-status", {"body": dict(id=segment, status=1)}),
        ],
    )
    assert observed["member/segment/user-page"]["data"]["items"][0]["id"] == segment
    assert proposal["targets"][0]["name"] == "华东客户"
    status = next(p for p in proposal["preview"] if p["field"] == "body.status")
    assert observed["member/segment/get"]["data"]["status"] == 0
    assert observed["member/segment/user-page"]["data"]["items"][0]["status"] == 1
    assert status["currentText"] == "关闭" and status["value"] == "1" and not status["unchanged"]
    await approve(proposal)
    assert (await api("GET", "member/segment/get", params=dict(id=segment)))["status"] == 1
    assert (await api("GET", "member/user/get", params=dict(id=segment)))["status"] == 1

    nested = dict(
        logicalOperator="and",
        conditions=[dict(field="nickname", operator="is_not_null")],
        groups=[rule],
    )
    group = await api(
        "POST", "member/segment/create", json=dict(name="积分达标会员", ruleExpression=nested)
    )
    await propose(
        "只把积分达标会员改名为活跃会员",
        [
            ("member/segment/get", {"query": {"id": group}}),
            (
                "member/segment/update",
                lambda reads: {
                    "body": dict(
                        id=group,
                        name="活跃会员",
                        ruleExpression=reads["member/segment/get"]["data"]["ruleExpression"],
                    )
                },
            ),
        ],
        1022018,
    )
    assert "ruleExpression.groups" in observed["member/segment/get"]["omitted"]
    unchanged = await api("GET", "member/segment/get", params=dict(id=group))
    assert unchanged["name"] == "积分达标会员"
    assert unchanged["ruleExpression"]["groups"] == [rule]

    for _ in range(2):
        proposal = await propose(
            "给会员渡山一号加 50 积分",
            [
                ("member/user/get", {"query": {"id": other}}),
                ("member/user/update-point", {"body": dict(id=other, changePoint=50)}),
            ],
        )
        assert all(field["field"] != "body.bizId" for field in proposal["preview"])
        await approve(proposal)
    assert (await api("GET", "member/user/get", params=dict(id=other)))["point"] == 100
    ledger = await api(
        "GET", "member/point/record/page", params=dict(page=1, pageSize=10, userId=other)
    )
    assert ledger["total"] == 2 and [item["point"] for item in ledger["items"]] == [50, 50]
    assert len({item["bizId"] for item in ledger["items"]}) == 2

    await api(
        "POST",
        "product/property/create",
        json=dict(name="款式", values=[dict(id=None, name=f"款式{i}") for i in range(1, 22)]),
    )
    page = dict(page=1, pageSize=1, name="款式")
    await propose(
        "更新款式",
        [
            ("product/property/page", {"query": page}),
            (
                "product/property/update",
                lambda results: {"body": results["product/property/page"]["data"]["items"][0]},
            ),
        ],
        1022018,
    )
    readback = observed["product/property/page"]
    assert len(readback["data"]["items"][0]["values"]) == 20
    assert "items[].values" in readback["omitted"]
    original = (await api("GET", "product/property/page", params=page))["items"][0]["values"]
    assert len(original) == 21 and "款式21" in {item["name"] for item in original}

    proposal = await propose(
        "去掉渡山的新人标签",
        [
            ("member/user/get", {"query": {"id": segment}}),
            ("member/tag/list", {"query": {"ids": tags}}),
            ("member/user/update", {"body": dict(id=segment, tagIds=tags[:1])}),
        ],
    )
    field = next(p for p in proposal["preview"] if p["field"] == "body.tagIds")
    assert field["valueText"] == "去掉：新人\n其余 1 项没有变化"
    await approve(proposal)
    assert (await api("GET", "member/user/get", params=dict(id=segment)))["tagIds"] == tags[:1]

    await api("PUT", "system/user/profile/update", json={"bio": "负责招生"})
    clear = ("system/user/profile/update", {"body": {"bio": None}})
    await propose("清空我的个人简介", [clear], 1022017)
    assert (await api("GET", "system/user/profile/get"))["bio"] == "负责招生"
    proposal = await propose("清空我的个人简介", [("system/user/profile/get", {}), clear])
    assert proposal["preview"][0]["currentText"] == "负责招生"
    await approve(proposal)
    assert (await api("GET", "system/user/profile/get"))["bio"] is None

    user = await api(
        "POST",
        "system/user/create",
        json=dict(
            username="testworker",
            nickname="待分配员工",
            password="Aa9!" + secrets.token_hex(8),
            postIds=[],
        ),
    )
    role = await api(
        "POST", "system/permission/role/create", json=dict(name="值班人员", code="shift", sort=1)
    )
    roles = "system/permission/list-user-roles"
    proposal = await propose(
        "给员工分配值班人员角色",
        [
            (roles, {"query": {"userId": user}}),
            ("system/permission/role/simple-list", {}),
            (
                "system/permission/assign-user-role",
                lambda results: {
                    "body": dict(
                        userId=user,
                        roleIds=[role],
                        authorizationRevision=results[roles]["data"]["authorizationRevision"],
                    )
                },
            ),
        ],
    )
    assert "全部角色" in proposal["caution"]
    assert (
        next(p for p in proposal["preview"] if p["field"] == "body.roleIds")["valueText"]
        == "新增：值班人员"
    )
    await approve(proposal)
    assert (await api("GET", roles, params={"userId": user}))["roleIds"] == [role]
