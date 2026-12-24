import ast
import asyncio
import io
import json
import os
import socket
import sys
import zipfile
from pathlib import Path
from uuid import uuid4

import pytest
import uvicorn

from fixtures.resource_ownership import ensure_within_controlled_temp


def resolve_codegen_frontend_origin(raw: str | None) -> str:
    if raw is None:
        return "http://localhost:5777"
    value = raw.strip()
    if not value:
        raise ValueError("DUSHAN_CODEGEN_FRONTEND_ORIGIN 显式设置时不能为空")
    return value.rstrip("/")


def prepare_codegen_browser_session(
    workdir_raw: str,
    *,
    port: int,
    source_id: str,
    table: str,
    frontend_origin: str,
    repo_root: Path | None = None,
) -> tuple[Path, Path, str]:
    """校验代码生成浏览器工作目录并写入本轮唯一 runId，拒绝历史完成标记。"""
    if not isinstance(workdir_raw, str) or not workdir_raw.strip():
        raise ValueError("DUSHAN_CODEGEN_WORKDIR 不能为空")
    work = ensure_within_controlled_temp(
        Path(workdir_raw.strip()),
        repo_root=repo_root,
        label="DUSHAN_CODEGEN_WORKDIR",
    )
    server_path = work / "browser-server.json"
    done_path = work / "browser-done.json"
    if done_path.exists():
        raise FileExistsError(f"目录中残留历史 browser-done.json，拒绝直接采信：{done_path}")
    if server_path.exists():
        raise FileExistsError(f"目录中残留历史 browser-server.json，拒绝复用旧目录：{server_path}")
    run_id = uuid4().hex
    work.mkdir(parents=True, exist_ok=True)
    temp_path = work / f".browser-server.{run_id}.tmp"
    temp_path.write_text(
        json.dumps(
            {
                "runId": run_id,
                "port": port,
                "pythonExecutable": str(Path(sys.executable).resolve()),
                "sourceId": source_id,
                "table": table,
                "frontendOrigin": frontend_origin,
            }
        ),
        encoding="utf-8",
    )
    os.replace(temp_path, server_path)
    return work, done_path, run_id


def verify_codegen_browser_done(done_path: Path, *, expected_run_id: str) -> dict:
    """核验 browser-done.json 与本轮 runId 一致且成功完成。"""
    payload = json.loads(done_path.read_text(encoding="utf-8"))
    assert isinstance(payload, dict), "browser-done.json 必须为 JSON 对象"
    assert "runId" in payload and payload["runId"] == expected_run_id, (
        f"browser-done.json runId 不匹配：期望 {expected_run_id}"
    )
    assert "success" in payload and payload["success"] is True, (
        "浏览器流程未全部通过，参见 browser-result.json"
    )
    assert isinstance(payload["attemptId"], str) and payload["attemptId"]
    result = json.loads(done_path.with_name("browser-result.json").read_text(encoding="utf-8"))
    assert result["runId"] == expected_run_id and result["attemptId"] == payload["attemptId"]
    assert result["success"] is True and result["errors"] == []
    return payload


@pytest.mark.asyncio(loop_scope="module")
@pytest.mark.skipif(
    os.environ.get("DUSHAN_CODEGEN_BROWSER") not in {"1", "replay"},
    reason="手动浏览器联调，仅使用本轮独立数据库",
)
async def test_codegen_browser_workflow(infra_app, infra_database, admin_client):
    if "DUSHAN_CODEGEN_WORKDIR" not in os.environ:
        raise ValueError("缺少 DUSHAN_CODEGEN_WORKDIR 环境变量")
    workdir_raw = os.environ["DUSHAN_CODEGEN_WORKDIR"]
    frontend_origin = resolve_codegen_frontend_origin(
        os.environ.get("DUSHAN_CODEGEN_FRONTEND_ORIGIN")
    )
    work = ensure_within_controlled_temp(Path(workdir_raw.strip()), label="DUSHAN_CODEGEN_WORKDIR")
    if (work / "browser-done.json").exists():
        raise FileExistsError(
            f"目录中残留历史 browser-done.json，拒绝直接采信：{work / 'browser-done.json'}"
        )
    if (work / "browser-server.json").exists():
        raise FileExistsError(
            f"目录中残留历史 browser-server.json，拒绝复用旧目录：{work / 'browser-server.json'}"
        )
    resources, database, connection = infra_database
    with connection.cursor() as cursor:
        cursor.execute("""
            CREATE TABLE qa_record (
                id BIGINT NOT NULL PRIMARY KEY COMMENT '编号',
                name VARCHAR(50) NOT NULL COMMENT '名称',
                status TINYINT NOT NULL DEFAULT 1 COMMENT '状态',
                amount DECIMAL(10,2) NOT NULL DEFAULT 0 COMMENT '金额',
                remark VARCHAR(255) NULL COMMENT '备注',
                creator VARCHAR(64) NOT NULL DEFAULT '',
                create_time DATETIME NOT NULL DEFAULT CURRENT_TIMESTAMP,
                updater VARCHAR(64) NOT NULL DEFAULT '',
                update_time DATETIME NOT NULL DEFAULT CURRENT_TIMESTAMP,
                deleted TINYINT NOT NULL DEFAULT 0
            ) COMMENT='代码生成测试记录'
        """)
    source = (
        await admin_client.post(
            "/admin-api/infra/data-source/create",
            json={
                "name": "代码生成独立测试源",
                "url": f"mysql+aiomysql://root@127.0.0.1:{resources['mysql_port']}/{database}?charset=utf8mb4",
                "status": 1,
                "dbType": "mysql",
                "sourceType": 1,
                "isDefault": False,
            },
        )
    ).json()
    assert source["code"] == 0
    if os.environ["DUSHAN_CODEGEN_BROWSER"] == "replay":
        imported = (
            await admin_client.post(
                "/admin-api/infra/codegen/create-list",
                json={"dataSourceConfigId": source["data"], "tableNames": ["qa_record"]},
            )
        ).json()
        assert imported["code"] == 0
    with socket.socket() as listener:
        listener.bind(("127.0.0.1", 0))
        port = listener.getsockname()[1]
    server = uvicorn.Server(
        uvicorn.Config(
            infra_app,
            host="127.0.0.1",
            port=port,
            lifespan="off",
            access_log=False,
            log_level="warning",
            log_config=None,
        )
    )
    task = asyncio.create_task(server.serve())
    try:
        async with asyncio.timeout(15):
            while not server.started:
                await asyncio.sleep(0.1)
        _, done_path, run_id = prepare_codegen_browser_session(
            workdir_raw,
            port=port,
            source_id=source["data"],
            table="qa_record",
            frontend_origin=frontend_origin,
        )
        if os.environ["DUSHAN_CODEGEN_BROWSER"] == "1":
            async with asyncio.timeout(1200):
                while not done_path.exists():
                    await asyncio.sleep(0.5)
            verify_codegen_browser_done(done_path, expected_run_id=run_id)

        page = (
            await admin_client.get(
                "/admin-api/infra/codegen/table/page",
                params={"tableName": "qa_record", "page": 1, "pageSize": 20},
            )
        ).json()
        assert page["code"] == 0 and page["data"]["total"] == 1
        table_id = page["data"]["items"][0]["id"]
        detail = (
            await admin_client.get("/admin-api/infra/codegen/detail", params={"tableId": table_id})
        ).json()
        assert detail["code"] == 0
        if os.environ["DUSHAN_CODEGEN_BROWSER"] == "replay":
            from module_infra.controller.admin.codegen.vo.codegen_column_update_req_vo import (
                CodegenColumnUpdateReqVO,
            )
            from module_infra.controller.admin.codegen.vo.codegen_table_update_req_vo import (
                CodegenTableUpdateReqVO,
            )

            table_fields = {field.alias for field in CodegenTableUpdateReqVO.model_fields.values()}
            column_fields = {
                field.alias for field in CodegenColumnUpdateReqVO.model_fields.values()
            }
            payload = {
                "table": {
                    key: value
                    for key, value in detail["data"]["table"].items()
                    if key in table_fields
                },
                "columns": [
                    {key: value for key, value in column.items() if key in column_fields}
                    for column in detail["data"]["columns"]
                ],
            }
            payload["table"].update(enableExport=True, remark="API隔离回放", parentMenuId="0")
            saved = (await admin_client.put("/admin-api/infra/codegen/update", json=payload)).json()
            assert saved["code"] == 0
            detail = (
                await admin_client.get(
                    "/admin-api/infra/codegen/detail", params={"tableId": table_id}
                )
            ).json()
            assert detail["data"]["table"]["remark"] == "API隔离回放"
            assert detail["data"]["table"]["parentMenuId"] == "0"
            refreshed_page = (
                await admin_client.get(
                    "/admin-api/infra/codegen/table/page", params={"page": 1, "pageSize": 20}
                )
            ).json()
            assert refreshed_page["code"] == 0
        preview = (
            await admin_client.get("/admin-api/infra/codegen/preview", params={"tableId": table_id})
        ).json()
        assert preview["code"] == 0
        generated = work / "generated"
        for item in preview["data"]:
            output = (generated / item["filePath"]).resolve()
            assert output.is_relative_to(generated.resolve())
            if output.suffix == ".py":
                ast.parse(item["code"], filename=item["filePath"])
        downloaded = await admin_client.get(
            "/admin-api/infra/codegen/download", params={"tableId": table_id}
        )
        assert downloaded.status_code == 200
        assert downloaded.headers["content-type"].split(";")[0] in {
            "application/zip",
            "application/octet-stream",
        }
        with zipfile.ZipFile(io.BytesIO(downloaded.content)) as archive:
            assert set(archive.namelist()) == {item["filePath"] for item in preview["data"]}
            for item in preview["data"]:
                assert archive.read(item["filePath"]).decode() == item["code"]
        with connection.cursor() as cursor:
            cursor.execute(
                "ALTER TABLE qa_record ADD extra_note VARCHAR(20) NULL COMMENT '扩展备注'"
            )
        synced = (
            await admin_client.put(
                "/admin-api/infra/codegen/sync-from-db", params={"tableId": table_id}
            )
        ).json()
        assert synced["code"] == 0
        refreshed = (
            await admin_client.get("/admin-api/infra/codegen/detail", params={"tableId": table_id})
        ).json()
        assert "extra_note" in {column["columnName"] for column in refreshed["data"]["columns"]}
        deleted = (
            await admin_client.delete("/admin-api/infra/codegen/delete", params={"id": table_id})
        ).json()
        assert deleted["code"] == 0
        with connection.cursor() as cursor:
            cursor.execute("SELECT COUNT(*) FROM qa_record")
            assert cursor.fetchone()[0] == 0
    finally:
        server.should_exit = True
        try:
            await asyncio.wait_for(task, timeout=15)
        except TimeoutError:
            task.cancel()
            raise TimeoutError("代码生成浏览器宿主 uvicorn 退出超时（15s）") from None


def test_codegen_browser_session_rejects_stale_done_and_outside_workdir(tmp_path):
    """验证代码生成浏览器宿主拒绝残留 browser-done.json、错 runId 与越界工作目录。"""
    from fixtures.resource_ownership import ResourceOwnershipError

    temp_root = tmp_path / "Temp"
    work_dir = temp_root / "codegen-run-01"
    work_dir.mkdir(parents=True)

    with pytest.raises(ResourceOwnershipError):
        prepare_codegen_browser_session(
            str(tmp_path / "outside"),
            port=18081,
            source_id="1001",
            table="qa_record",
            frontend_origin="http://localhost:5777",
            repo_root=tmp_path,
        )

    with pytest.raises(ResourceOwnershipError):
        prepare_codegen_browser_session(
            str(temp_root),
            port=18081,
            source_id="1001",
            table="qa_record",
            frontend_origin="http://localhost:5777",
            repo_root=tmp_path,
        )

    with pytest.raises(ValueError, match="不能为空"):
        resolve_codegen_frontend_origin("   ")

    stale_done = work_dir / "browser-done.json"
    stale_done.write_text(json.dumps({"success": True}), encoding="utf-8")
    with pytest.raises(FileExistsError, match="browser-done.json"):
        prepare_codegen_browser_session(
            str(work_dir),
            port=18081,
            source_id="1001",
            table="qa_record",
            frontend_origin="http://localhost:5777",
            repo_root=tmp_path,
        )
    stale_done.unlink()

    _, done_path, run_id = prepare_codegen_browser_session(
        str(work_dir),
        port=18081,
        source_id="1001",
        table="qa_record",
        frontend_origin="http://localhost:5777",
        repo_root=tmp_path,
    )
    descriptor = json.loads((work_dir / "browser-server.json").read_text(encoding="utf-8"))
    assert descriptor["runId"] == run_id
    assert descriptor["frontendOrigin"] == "http://localhost:5777"

    for bad_done in (
        {"success": True},
        {"runId": "other-run", "success": True},
        {"runId": run_id, "success": False},
    ):
        done_path.write_text(json.dumps(bad_done), encoding="utf-8")
        with pytest.raises(AssertionError):
            verify_codegen_browser_done(done_path, expected_run_id=run_id)

    done = {"runId": run_id, "attemptId": "current", "success": True}
    done_path.write_text(json.dumps(done), encoding="utf-8")
    result_path = done_path.with_name("browser-result.json")
    for change in (
        {"attemptId": "other"},
        {"success": False},
        {"errors": ["operation"]},
    ):
        result_path.write_text(json.dumps({**done, "errors": [], **change}), encoding="utf-8")
        with pytest.raises(AssertionError):
            verify_codegen_browser_done(done_path, expected_run_id=run_id)
    result_path.write_text(json.dumps({**done, "errors": []}), encoding="utf-8")
    verified = verify_codegen_browser_done(done_path, expected_run_id=run_id)
    assert verified["success"] is True
