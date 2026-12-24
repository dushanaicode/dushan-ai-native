import asyncio
import base64
import json
import os
from pathlib import Path
from urllib.parse import urlsplit

import boto3
import pytest
from botocore.config import Config
from botocore.exceptions import ClientError
from httpx import ASGITransport, AsyncClient
from test_storage_buckets import isolated_buckets

from framework.common.exception import GlobalErrorCodeConstants
from framework.starter_security.public import SecurityErrorCodes
from module_infra.dal.mapper.file.file_mapper import FileMapper
from module_infra.definitions.constants.error_code_constants import ErrorCodeConstants
from module_infra.framework.file.core.client.s3.s3_file_client import S3FileClient
from module_infra.framework.file.core.client.s3.s3_file_client_config import S3FileClientConfig
from module_infra.framework.file.core.client.s3.s3_service_factory import S3ServiceFactory
from module_infra.service.file.file_service import FileService

_LIVE_PNG = base64.b64decode(
    "iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAQAAAC1HAwCAAAAC0lEQVR42mP8/x8AAwMCAO+jRZkAAAAASUVORK5CYII="
)


def test_file_space_menu_is_initialized(infra_database):
    with infra_database[2].cursor() as cursor:
        cursor.execute("SELECT name,component,path FROM system_menu WHERE id=10000000100211")
        assert cursor.fetchone() == ("文件空间", "infra/file/index", "list")


def test_s3_path_style_setting_is_used_for_signed_urls():
    config = S3FileClientConfig(
        endpoint="http://minio.internal:9000",
        bucket="file-space",
        access_key="fixture-key",
        access_secret="fixture-secret",
        region="us-east-1",
        enable_path_style_access=True,
    )
    client = S3ServiceFactory.create_client(config)
    try:
        url = client.generate_presigned_url(
            "get_object", Params={"Bucket": config.bucket, "Key": "docs/readme.txt"}
        )
        assert urlsplit(url).hostname == "minio.internal"
        assert urlsplit(url).path == "/file-space/docs/readme.txt"
    finally:
        client.close()


@pytest.mark.asyncio(loop_scope="module")
async def test_selected_storage_and_directory_upload_roundtrip(admin_client, infra_app):
    created = (
        await admin_client.post(
            "/admin-api/infra/file/config/create",
            json={
                "name": "File space fixture",
                "storage": 1,
                "config": {"domain": "http://testserver"},
            },
        )
    ).json()
    assert created["code"] == 0, created
    config_id = created["data"]
    for prefix in ("docs_1/", "docsX1/"):
        made = (
            await admin_client.post(
                "/admin-api/infra/file/create-directory",
                json={"configId": config_id, "directoryPath": prefix},
            )
        ).json()
        assert made["code"] == 0, made
        response = (
            await admin_client.post(
                "/admin-api/infra/file/upload",
                data={"configId": config_id, "directory": prefix, "visibility": "public"},
                files={"file": ("readme.txt", b"file-space-content", "text/plain")},
            )
        ).json()
        assert response["code"] == 0, response
    listed = (
        await admin_client.get(
            "/admin-api/infra/file/list-objects",
            params={"configId": config_id, "prefix": "docs_1/"},
        )
    ).json()
    assert listed["code"] == 0, listed
    assert len(listed["data"]["objects"]) == 1
    item = listed["data"]["objects"][0]
    assert item["name"] == "readme.txt"
    assert item["key"].startswith("docs_1/")
    searched = (
        await admin_client.get(
            "/admin-api/infra/file/search",
            params={
                "configId": config_id,
                "prefix": "docs_1/",
                "keyword": "readme",
                "page": 1,
                "pageSize": 20,
            },
        )
    ).json()
    assert searched["code"] == 0, searched
    assert searched["data"]["total"] == 1
    assert searched["data"]["items"][0]["path"] == item["key"]
    async with AsyncClient(
        transport=ASGITransport(app=infra_app), base_url="http://testserver"
    ) as public:
        response = await public.get(urlsplit(item["url"]).path)
        assert response.content == b"file-space-content"
    renamed = (
        await admin_client.post(
            "/admin-api/infra/file/rename",
            json={"configId": config_id, "oldKey": item["key"], "newName": "renamed.txt"},
        )
    ).json()
    assert renamed["code"] == 0, renamed
    deleted = (
        await admin_client.delete(
            "/admin-api/infra/file/delete-by-key",
            params={"configId": config_id, "key": "docs_1/renamed.txt"},
        )
    ).json()
    assert deleted["code"] == 0, deleted
    refreshed = (
        await admin_client.get(
            "/admin-api/infra/file/list-objects",
            params={"configId": config_id, "prefix": "docs_1/"},
        )
    ).json()
    assert refreshed["data"]["objects"] == []


@pytest.mark.asyncio(loop_scope="module")
async def test_private_minio_bucket_switch_and_authenticated_read(admin_client, infra_app):
    resource_path = os.environ.get("DUSHAN_FILE_TEST_MINIO")
    if resource_path is None:
        pytest.skip("需要独立 MinIO 资源清单")
    resource = json.loads(Path(resource_path).read_text(encoding="utf-8"))
    assert (
        Path(resource_path).resolve().is_relative_to(Path(__file__).resolve().parents[2] / "Temp")
    )
    assert resource["container"] == "dushan-file-space-minio"
    endpoint = f"http://127.0.0.1:{resource['port']}"
    storage = boto3.client(
        "s3",
        endpoint_url=endpoint,
        aws_access_key_id="file-space-fixture",
        aws_secret_access_key="fixture-only-secret",
        region_name="us-east-1",
        config=Config(signature_version="s3v4", s3={"addressing_style": "path"}),
    )
    with isolated_buckets(storage, "file-space-a", "file-space-b") as (bucket_a, bucket_b):
        created = (
            await admin_client.post(
                "/admin-api/infra/file/config/create",
                json={
                    "name": "Private MinIO",
                    "storage": 20,
                    "config": {
                        "endpoint": endpoint,
                        "bucket": bucket_a,
                        "accessKey": "file-space-fixture",
                        "accessSecret": "fixture-only-secret",
                        "region": "us-east-1",
                        "enablePathStyleAccess": True,
                    },
                },
            )
        ).json()
        assert created["code"] == 0, created
        identifier = created["data"]
        config = (
            await admin_client.get("/admin-api/infra/file/config/get", params={"id": identifier})
        ).json()["data"]
        assert "accessKey" not in config["config"] and "accessSecret" not in config["config"]
        config["config"]["bucket"] = bucket_b
        rejected = (
            await admin_client.put(
                "/admin-api/infra/file/config/update",
                json={
                    "id": identifier,
                    "name": config["name"],
                    "storage": 20,
                    "config": config["config"],
                },
            )
        ).json()
        assert rejected["code"] == GlobalErrorCodeConstants.VALIDATION_ERROR.code, rejected
        config["config"]["accessKey"] = "file-space-fixture"
        config["config"]["accessSecret"] = "fixture-only-secret"
        updated = (
            await admin_client.put(
                "/admin-api/infra/file/config/update",
                json={
                    "id": identifier,
                    "name": config["name"],
                    "storage": 20,
                    "config": config["config"],
                },
            )
        ).json()
        assert updated["code"] == 0, updated
        uploaded = (
            await admin_client.post(
                "/admin-api/infra/file/upload",
                data={"configId": identifier, "directory": "docs", "visibility": "private"},
                files={"file": ("private.txt", b"private-file-content", "text/plain")},
            )
        ).json()
        assert uploaded["code"] == 0, uploaded
        assert not storage.list_objects_v2(Bucket=bucket_a).get("Contents")
        listing = (
            await admin_client.get(
                "/admin-api/infra/file/list-objects",
                params={"configId": identifier, "prefix": "docs/"},
            )
        ).json()
        assert listing["code"] == 0, listing
        item = listing["data"]["objects"][0]
        assert item["name"] == "private.txt"
        assert item["url"] == uploaded["data"]
        assert item["url"].startswith(f"/admin-api/infra/file/private/{identifier}/")
        async with AsyncClient(
            transport=ASGITransport(app=infra_app), base_url="http://testserver"
        ) as public:
            denied = await public.get(item["url"])
            assert denied.json()["code"] == SecurityErrorCodes.MISSING.code
            assert denied.headers["www-authenticate"] == "Bearer"
            anonymous_path = f"/admin-api/infra/file/{identifier}/get/{item['key']}"
            missing = await public.get(anonymous_path)
            assert missing.json()["code"] == ErrorCodeConstants.FILE_NOT_EXISTS.code
        downloaded = await admin_client.get(item["url"])
        assert downloaded.status_code == 200 and downloaded.content == b"private-file-content"
        found = (
            await admin_client.get(
                "/admin-api/infra/file/search",
                params={"configId": identifier, "keyword": "private", "page": 1, "pageSize": 20},
            )
        ).json()
        assert found["code"] == 0, found
        assert found["data"]["items"][0]["path"] == item["key"]
        assert found["data"]["items"][0]["url"] == uploaded["data"]
        assert (
            await admin_client.delete(
                "/admin-api/infra/file/delete-by-key",
                params={"configId": identifier, "key": item["key"]},
            )
        ).json()["code"] == 0


@pytest.mark.asyncio(loop_scope="module")
async def test_live_mysql_and_minio_consistency_and_isolation(admin_client, infra_app, monkeypatch):
    """真 MySQL + 大小写敏感 MinIO 端到端验证：大小写/等价键、未登记、私有、共根、并发同目的、换端点、退域与登记失败可恢复。"""
    resource_path = os.environ.get("DUSHAN_FILE_TEST_MINIO")
    if resource_path is None:
        pytest.skip("需要独立 MinIO 资源清单")
    resource = json.loads(Path(resource_path).read_text(encoding="utf-8"))
    assert (
        Path(resource_path).resolve().is_relative_to(Path(__file__).resolve().parents[2] / "Temp")
    )
    assert resource["container"] == "dushan-file-space-minio"
    endpoint = f"http://127.0.0.1:{resource['port']}"
    storage = boto3.client(
        "s3",
        endpoint_url=endpoint,
        aws_access_key_id="file-space-fixture",
        aws_secret_access_key="fixture-only-secret",
        region_name="us-east-1",
        config=Config(signature_version="s3v4", s3={"addressing_style": "path"}),
    )

    async def _upload_and_rename(
        config_id: int, directory: str, filename: str, content: bytes, mime: str, visibility: str
    ) -> str:
        before = {
            obj["key"]
            for obj in (
                await admin_client.get(
                    "/admin-api/infra/file/list-objects",
                    params={"configId": config_id, "prefix": f"{directory}/"},
                )
            ).json()["data"]["objects"]
        }
        up = (
            await admin_client.post(
                "/admin-api/infra/file/upload",
                data={"configId": config_id, "directory": directory, "visibility": visibility},
                files={"file": (filename, content, mime)},
            )
        ).json()
        assert up["code"] == 0, up
        after = (
            await admin_client.get(
                "/admin-api/infra/file/list-objects",
                params={"configId": config_id, "prefix": f"{directory}/"},
            )
        ).json()["data"]["objects"]
        new_keys = [obj["key"] for obj in after if obj["key"] not in before]
        assert len(new_keys) == 1, new_keys
        rn = (
            await admin_client.post(
                "/admin-api/infra/file/rename",
                json={"configId": config_id, "oldKey": new_keys[0], "newName": filename},
            )
        ).json()
        assert rn["code"] == 0, rn
        return f"{directory}/{filename}"

    with isolated_buckets(storage, "consistency-main", "consistency-alt") as (
        bucket_main,
        bucket_alt,
    ):
        created = (
            await admin_client.post(
                "/admin-api/infra/file/config/create",
                json={
                    "name": "Live Consistency MinIO",
                    "storage": 20,
                    "config": {
                        "endpoint": endpoint,
                        "bucket": bucket_main,
                        "accessKey": "file-space-fixture",
                        "accessSecret": "fixture-only-secret",
                        "region": "us-east-1",
                        "domain": "http://testserver",
                        "enablePathStyleAccess": True,
                    },
                },
            )
        ).json()
        assert created["code"] == 0, created
        config_id = created["data"]

        # 1) 共根冲突：规范化后同端点同桶拒绝创建
        overlap = (
            await admin_client.post(
                "/admin-api/infra/file/config/create",
                json={
                    "name": "Duplicate MinIO Root",
                    "storage": 20,
                    "config": {
                        "endpoint": f"HTTP://127.0.0.1:{resource['port']}/",
                        "bucket": bucket_main,
                        "accessKey": "file-space-fixture",
                        "accessSecret": "fixture-only-secret",
                        "region": "us-east-1",
                        "enablePathStyleAccess": True,
                    },
                },
            )
        ).json()
        assert overlap["code"] == GlobalErrorCodeConstants.CONFLICT.code, overlap

        # 2) 大小写与等价键、私有、未登记与匿名内容 + 正确 MIME
        await _upload_and_rename(config_id, "docs", "Public.png", _LIVE_PNG, "image/png", "public")
        await _upload_and_rename(
            config_id, "docs", "secret.png", b"PRIVATE_BYTES", "text/plain", "private"
        )
        await _upload_and_rename(config_id, "docs", "SECRET.png", _LIVE_PNG, "image/png", "public")
        storage.put_object(
            Bucket=bucket_main, Key="docs/public.png", Body=b"UNREG_CASE", IfNoneMatch="*"
        )
        storage.put_object(
            Bucket=bucket_main, Key="docs/Public.png ", Body=b"UNREG_SPACE", IfNoneMatch="*"
        )

        async with AsyncClient(
            transport=ASGITransport(app=infra_app), base_url="http://testserver"
        ) as public:
            for blocked_path in (
                f"/admin-api/infra/file/{config_id}/get/docs/public.png",
                f"/admin-api/infra/file/{config_id}/get/docs/Public.png%20",
                f"/admin-api/infra/file/{config_id}/get/docs//Public.png",
                f"/admin-api/infra/file/{config_id}/get/docs/secret.png",
            ):
                resp = await public.get(blocked_path)
                assert resp.json()["code"] == ErrorCodeConstants.FILE_NOT_EXISTS.code, (
                    blocked_path,
                    resp.text,
                )
            ok_public = await public.get(f"/admin-api/infra/file/{config_id}/get/docs/Public.png")
            assert ok_public.status_code == 200
            assert ok_public.content == _LIVE_PNG
            assert ok_public.headers["content-type"].split(";")[0] == "image/png"
            assert ok_public.headers["x-content-type-options"] == "nosniff"

        # 3) 未登记对象拒绝删除与改名，物理对象保持完好
        unreg_del = (
            await admin_client.delete(
                "/admin-api/infra/file/delete-by-key",
                params={"configId": config_id, "key": "docs/public.png"},
            )
        ).json()
        assert unreg_del["code"] == ErrorCodeConstants.FILE_NOT_EXISTS.code, unreg_del
        unreg_rn = (
            await admin_client.post(
                "/admin-api/infra/file/rename",
                json={"configId": config_id, "oldKey": "docs/public.png", "newName": "hijack.png"},
            )
        ).json()
        assert unreg_rn["code"] == ErrorCodeConstants.FILE_NOT_EXISTS.code, unreg_rn
        assert (
            storage.get_object(Bucket=bucket_main, Key="docs/public.png")["Body"].read()
            == b"UNREG_CASE"
        )

        # 4) 存在公开文件时禁止直接换域
        domain_blocked = (
            await admin_client.put(
                "/admin-api/infra/file/config/update",
                json={
                    "id": config_id,
                    "name": "Live Consistency MinIO",
                    "storage": 20,
                    "config": {
                        "endpoint": endpoint,
                        "bucket": bucket_main,
                        "region": "us-east-1",
                        "domain": "https://retired.example.test",
                        "enablePathStyleAccess": True,
                    },
                },
            )
        ).json()
        assert domain_blocked["code"] == ErrorCodeConstants.FILE_CONFIG_HAS_FILE.code, (
            domain_blocked
        )

        # 5) 并发同目的改名：严格一胜一败，败方源对象可恢复
        await _upload_and_rename(config_id, "race", "a.txt", b"WINNER_A", "text/plain", "private")
        await _upload_and_rename(config_id, "race", "b.txt", b"WINNER_B", "text/plain", "private")
        r1, r2 = await asyncio.gather(
            admin_client.post(
                "/admin-api/infra/file/rename",
                json={"configId": config_id, "oldKey": "race/a.txt", "newName": "target.txt"},
            ),
            admin_client.post(
                "/admin-api/infra/file/rename",
                json={"configId": config_id, "oldKey": "race/b.txt", "newName": "target.txt"},
            ),
        )
        codes = [r1.json()["code"], r2.json()["code"]]
        assert codes.count(0) == 1, (r1.json(), r2.json())
        target_body = storage.get_object(Bucket=bucket_main, Key="race/target.txt")["Body"].read()
        assert target_body in (b"WINNER_A", b"WINNER_B")
        loser_key, loser_expected = (
            ("race/b.txt", b"WINNER_B")
            if target_body == b"WINNER_A"
            else ("race/a.txt", b"WINNER_A")
        )
        assert (
            storage.get_object(Bucket=bucket_main, Key=loser_key)["Body"].read() == loser_expected
        )
        loser_download = await admin_client.get(
            f"/admin-api/infra/file/private/{config_id}/{loser_key}"
        )
        assert loser_download.status_code == 200 and loser_download.content == loser_expected

        # 6) 登记失败时旧对象可恢复且暂存目标回退
        await _upload_and_rename(
            config_id, "keep", "orig.txt", b"KEEP_RECOVERABLE", "text/plain", "private"
        )

        async def _fail_update(self, *args, **kwargs):
            raise RuntimeError("simulated db update failure")

        async def _fail_delete(self, *args, **kwargs):
            raise RuntimeError("simulated db delete failure")

        with monkeypatch.context() as mp:
            mp.setattr(FileMapper, "update_by_id", _fail_update)
            rn_fail = (
                await admin_client.post(
                    "/admin-api/infra/file/rename",
                    json={"configId": config_id, "oldKey": "keep/orig.txt", "newName": "moved.txt"},
                )
            ).json()
            assert rn_fail["code"] != 0, rn_fail
        assert (
            storage.get_object(Bucket=bucket_main, Key="keep/orig.txt")["Body"].read()
            == b"KEEP_RECOVERABLE"
        )
        with pytest.raises(ClientError):
            storage.head_object(Bucket=bucket_main, Key="keep/moved.txt")

        with monkeypatch.context() as mp:
            mp.setattr(FileMapper, "delete_by_id", _fail_delete)
            del_fail = (
                await admin_client.delete(
                    "/admin-api/infra/file/delete-by-key",
                    params={"configId": config_id, "key": "keep/orig.txt"},
                )
            ).json()
            assert del_fail["code"] != 0, del_fail
        assert (
            storage.get_object(Bucket=bucket_main, Key="keep/orig.txt")["Body"].read()
            == b"KEEP_RECOVERABLE"
        )

        # 7) 空配置换端点必须提供新凭据
        empty_cfg = (
            await admin_client.post(
                "/admin-api/infra/file/config/create",
                json={
                    "name": "Switch Endpoint MinIO",
                    "storage": 20,
                    "config": {
                        "endpoint": endpoint,
                        "bucket": bucket_alt,
                        "accessKey": "file-space-fixture",
                        "accessSecret": "fixture-only-secret",
                        "region": "us-east-1",
                        "enablePathStyleAccess": True,
                    },
                },
            )
        ).json()
        assert empty_cfg["code"] == 0, empty_cfg
        alt_id = empty_cfg["data"]
        no_cred_switch = (
            await admin_client.put(
                "/admin-api/infra/file/config/update",
                json={
                    "id": alt_id,
                    "name": "Switch Endpoint MinIO",
                    "storage": 20,
                    "config": {
                        "endpoint": "https://other.example.test",
                        "bucket": bucket_alt,
                        "region": "us-east-1",
                        "enablePathStyleAccess": True,
                    },
                },
            )
        ).json()
        assert no_cred_switch["code"] == GlobalErrorCodeConstants.VALIDATION_ERROR.code, (
            no_cred_switch
        )


@pytest.mark.asyncio(loop_scope="module")
async def test_live_mysql_db_pagination_rename_and_image_admission(admin_client, infra_app):
    """真 MySQL（无 MinIO）端到端验证：DB 105 项跨页、非法游标 400、第 101 项搜索、重复路径段改名、伪图片与公开素材准入。"""
    db_cfg_resp = (
        await admin_client.post(
            "/admin-api/infra/file/config/create",
            json={
                "name": "Live Pagination DB",
                "storage": 1,
                "config": {"domain": "http://testserver"},
            },
        )
    ).json()
    assert db_cfg_resp["code"] == 0, db_cfg_resp
    db_config_id = db_cfg_resp["data"]
    assert (
        await admin_client.put(
            "/admin-api/infra/file/config/update-master",
            params={"id": db_config_id},
        )
    ).json()["code"] == 0

    for idx in range(105):
        up = (
            await admin_client.post(
                "/admin-api/infra/file/upload",
                data={"configId": db_config_id, "directory": "batch", "visibility": "private"},
                files={"file": (f"item-{idx:03d}.txt", b"row", "text/plain")},
            )
        ).json()
        assert up["code"] == 0, up

    db_p1 = (
        await admin_client.get(
            "/admin-api/infra/file/list-objects",
            params={"configId": db_config_id, "prefix": "batch/", "maxKeys": 60},
        )
    ).json()
    assert db_p1["code"] == 0, db_p1
    assert len(db_p1["data"]["objects"]) == 60
    assert db_p1["data"]["isTruncated"] is True
    assert db_p1["data"]["nextMarker"] != ""

    db_p2 = (
        await admin_client.get(
            "/admin-api/infra/file/list-objects",
            params={
                "configId": db_config_id,
                "prefix": "batch/",
                "marker": db_p1["data"]["nextMarker"],
                "maxKeys": 60,
            },
        )
    ).json()
    assert db_p2["code"] == 0, db_p2
    assert len(db_p2["data"]["objects"]) == 45
    assert db_p2["data"]["isTruncated"] is False
    assert db_p2["data"]["nextMarker"] == ""
    db_keys = [obj["key"] for obj in db_p1["data"]["objects"] + db_p2["data"]["objects"]]
    assert len(db_keys) == 105 and len(set(db_keys)) == 105

    bad_marker = (
        await admin_client.get(
            "/admin-api/infra/file/list-objects",
            params={"configId": db_config_id, "prefix": "batch/", "marker": "bad-marker"},
        )
    ).json()
    assert bad_marker["code"] == GlobalErrorCodeConstants.BAD_REQUEST.code, bad_marker

    too_many_keys = (
        await admin_client.delete(
            "/admin-api/infra/file/delete-by-keys",
            params=[
                ("configId", db_config_id),
                *(("keys", f"batch/k-{i}.txt") for i in range(101)),
            ],
        )
    ).json()
    assert too_many_keys["code"] == GlobalErrorCodeConstants.VALIDATION_ERROR.code, too_many_keys

    s_p1 = (
        await admin_client.get(
            "/admin-api/infra/file/search",
            params={
                "configId": db_config_id,
                "prefix": "batch/",
                "keyword": "item-",
                "page": 1,
                "pageSize": 100,
            },
        )
    ).json()
    assert s_p1["code"] == 0 and s_p1["data"]["total"] == 105
    assert len(s_p1["data"]["items"]) == 100
    s_p2 = (
        await admin_client.get(
            "/admin-api/infra/file/search",
            params={
                "configId": db_config_id,
                "prefix": "batch/",
                "keyword": "item-",
                "page": 2,
                "pageSize": 100,
            },
        )
    ).json()
    assert s_p2["code"] == 0 and len(s_p2["data"]["items"]) == 5
    searched_ids = [item["id"] for item in s_p1["data"]["items"] + s_p2["data"]["items"]]
    assert len(searched_ids) == 105 and len(set(searched_ids)) == 105

    # 重复路径段文件与目录改名：URL 精确按完整对象路径重建
    seg_up = (
        await admin_client.post(
            "/admin-api/infra/file/upload",
            data={"configId": db_config_id, "directory": "seg/a/seg/a", "visibility": "public"},
            files={"file": ("seg.png", _LIVE_PNG, "image/png")},
        )
    ).json()
    assert seg_up["code"] == 0, seg_up
    seg_listed = (
        await admin_client.get(
            "/admin-api/infra/file/list-objects",
            params={"configId": db_config_id, "prefix": "seg/a/seg/a/"},
        )
    ).json()
    seg_key = seg_listed["data"]["objects"][0]["key"]
    assert (
        await admin_client.post(
            "/admin-api/infra/file/rename",
            json={"configId": db_config_id, "oldKey": seg_key, "newName": "renamed.png"},
        )
    ).json()["code"] == 0
    assert (
        await admin_client.post(
            "/admin-api/infra/file/rename",
            json={"configId": db_config_id, "oldKey": "seg/a/", "newName": "b"},
        )
    ).json()["code"] == 0

    async with AsyncClient(
        transport=ASGITransport(app=infra_app), base_url="http://testserver"
    ) as public:
        moved_resp = await public.get(
            f"/admin-api/infra/file/{db_config_id}/get/seg/b/seg/a/renamed.png"
        )
        assert moved_resp.status_code == 200
        assert moved_resp.content == _LIVE_PNG

        # 伪图片拒认 + public-image 公开可读 + form-image 私有拒绝匿名
        fake_up = (
            await admin_client.post(
                "/admin-api/infra/file/upload",
                data={"configId": db_config_id, "directory": "check", "visibility": "public"},
                files={"file": ("fake.png", b"<html>spoof</html>", "image/png")},
            )
        ).json()
        assert fake_up["code"] == 0, fake_up
        fake_get = await public.get(urlsplit(fake_up["data"]).path)
        assert fake_get.status_code == 200
        assert fake_get.headers["content-disposition"].startswith("attachment;")
        assert fake_get.headers["x-content-type-options"] == "nosniff"

        fake_biz = (
            await admin_client.post(
                "/admin-api/infra/file/business-upload",
                data={"usage": "public-image"},
                files={"file": ("fake.png", b"<html>spoof</html>", "image/png")},
            )
        ).json()
        assert fake_biz["code"] == ErrorCodeConstants.FILE_UPLOAD_TYPE_NOT_ALLOWED.code

        pub_img = (
            await admin_client.post(
                "/admin-api/infra/file/business-upload",
                data={"usage": "public-image"},
                files={"file": ("level-icon.png", _LIVE_PNG, "image/png")},
            )
        ).json()
        assert pub_img["code"] == 0, pub_img
        pub_get = await public.get(urlsplit(pub_img["data"]).path)
        assert pub_get.status_code == 200
        assert pub_get.headers["content-disposition"].startswith("inline;")

        priv_img = (
            await admin_client.post(
                "/admin-api/infra/file/business-upload",
                data={"usage": "form-image"},
                files={"file": ("private.png", _LIVE_PNG, "image/png")},
            )
        ).json()
        assert priv_img["code"] == 0, priv_img
        assert priv_img["data"].startswith(f"/admin-api/infra/file/private/{db_config_id}/")
        priv_denied = await public.get(priv_img["data"])
        assert priv_denied.json()["code"] == SecurityErrorCodes.MISSING.code
        assert priv_denied.headers["www-authenticate"] == "Bearer"

    application = infra_app.state.application_context
    with application.execution(), infra_app.state.database.scope():
        file_service = application.container.get(FileService)
        assert await file_service.is_public_image_url(fake_up["data"]) is False
        assert await file_service.is_public_image_url(pub_img["data"]) is True
        assert await file_service.is_public_image_url(priv_img["data"]) is False


@pytest.mark.asyncio(loop_scope="module")
async def test_live_mysql_and_minio_thousand_page_and_first_upload_race(
    admin_client, infra_app, monkeypatch
):
    """真 MySQL + 隔离 MinIO 端到端验证：S3 千项跨页游标与首次上传并发换桶冲突清理。"""
    resource_path = os.environ.get("DUSHAN_FILE_TEST_MINIO")
    if resource_path is None:
        pytest.skip("需要独立 MinIO 资源清单")
    resource = json.loads(Path(resource_path).read_text(encoding="utf-8"))
    assert (
        Path(resource_path).resolve().is_relative_to(Path(__file__).resolve().parents[2] / "Temp")
    )
    assert resource["container"] == "dushan-file-space-minio"
    endpoint = f"http://127.0.0.1:{resource['port']}"
    storage = boto3.client(
        "s3",
        endpoint_url=endpoint,
        aws_access_key_id="file-space-fixture",
        aws_secret_access_key="fixture-only-secret",
        region_name="us-east-1",
        config=Config(signature_version="s3v4", s3={"addressing_style": "path"}),
    )

    with isolated_buckets(storage, "pagination-live", "race-live-a", "race-live-b") as (
        bucket_page,
        bucket_race_a,
        bucket_race_b,
    ):
        # 1) S3 超过 1000 项：跨页续读完整覆盖 1005 项，截断游标有效
        s3_cfg_resp = (
            await admin_client.post(
                "/admin-api/infra/file/config/create",
                json={
                    "name": "Live Pagination MinIO",
                    "storage": 20,
                    "config": {
                        "endpoint": endpoint,
                        "bucket": bucket_page,
                        "accessKey": "file-space-fixture",
                        "accessSecret": "fixture-only-secret",
                        "region": "us-east-1",
                        "enablePathStyleAccess": True,
                    },
                },
            )
        ).json()
        assert s3_cfg_resp["code"] == 0, s3_cfg_resp
        s3_config_id = s3_cfg_resp["data"]

        for idx in range(1005):
            storage.put_object(
                Bucket=bucket_page,
                Key=f"many/item-{idx:04d}.txt",
                Body=b"ok",
                IfNoneMatch="*",
                ContentType="text/plain",
            )

        page1 = (
            await admin_client.get(
                "/admin-api/infra/file/list-objects",
                params={"configId": s3_config_id, "prefix": "many/"},
            )
        ).json()
        assert page1["code"] == 0, page1
        assert len(page1["data"]["objects"]) == 1000
        assert page1["data"]["isTruncated"] is True
        assert page1["data"]["nextMarker"] != ""

        page2 = (
            await admin_client.get(
                "/admin-api/infra/file/list-objects",
                params={
                    "configId": s3_config_id,
                    "prefix": "many/",
                    "marker": page1["data"]["nextMarker"],
                },
            )
        ).json()
        assert page2["code"] == 0, page2
        assert len(page2["data"]["objects"]) == 5
        assert page2["data"]["isTruncated"] is False
        assert page2["data"]["nextMarker"] == ""
        all_s3_keys = [obj["key"] for obj in page1["data"]["objects"] + page2["data"]["objects"]]
        assert len(all_s3_keys) == 1005 and len(set(all_s3_keys)) == 1005

        # 2) 首次上传与修改存储桶并发竞态：登记冲突回退，在途客户端延迟关闭，旧桶物理对象彻底清理
        race_cfg_resp = (
            await admin_client.post(
                "/admin-api/infra/file/config/create",
                json={
                    "name": "Live Race MinIO",
                    "storage": 20,
                    "config": {
                        "endpoint": endpoint,
                        "bucket": bucket_race_a,
                        "accessKey": "file-space-fixture",
                        "accessSecret": "fixture-only-secret",
                        "region": "us-east-1",
                        "enablePathStyleAccess": True,
                    },
                },
            )
        ).json()
        assert race_cfg_resp["code"] == 0, race_cfg_resp
        race_config_id = race_cfg_resp["data"]
        race_config_int = int(race_config_id)

        upload_written = asyncio.Event()
        resume_upload = asyncio.Event()
        original_s3_upload = S3FileClient.upload

        async def _paused_s3_upload(self, path, content, file_type=None):
            result = await original_s3_upload(self, path, content, file_type)
            if self.get_id() == race_config_int:
                upload_written.set()
                await asyncio.wait_for(resume_upload.wait(), timeout=10.0)
            return result

        with monkeypatch.context() as mp:
            mp.setattr(S3FileClient, "upload", _paused_s3_upload)
            upload_task = asyncio.create_task(
                admin_client.post(
                    "/admin-api/infra/file/upload",
                    data={
                        "configId": race_config_id,
                        "directory": "race",
                        "visibility": "public",
                    },
                    files={"file": ("first.png", _LIVE_PNG, "image/png")},
                )
            )
            try:
                await asyncio.wait_for(upload_written.wait(), timeout=10.0)
                moved = (
                    await admin_client.put(
                        "/admin-api/infra/file/config/update",
                        json={
                            "id": race_config_id,
                            "name": "Live Race MinIO",
                            "storage": 20,
                            "config": {
                                "endpoint": endpoint,
                                "bucket": bucket_race_b,
                                "accessKey": "file-space-fixture",
                                "accessSecret": "fixture-only-secret",
                                "region": "us-east-1",
                                "enablePathStyleAccess": True,
                            },
                        },
                    )
                ).json()
                assert moved["code"] == 0, moved
                resume_upload.set()
                upload_resp = (await asyncio.wait_for(upload_task, timeout=10.0)).json()
            finally:
                if not upload_task.done():
                    resume_upload.set()
                    upload_task.cancel()
                    try:
                        await asyncio.wait_for(upload_task, timeout=5.0)
                    except (asyncio.CancelledError, TimeoutError):
                        pass

        assert upload_resp["code"] == GlobalErrorCodeConstants.CONFLICT.code, upload_resp
        assert not storage.list_objects_v2(Bucket=bucket_race_a).get("Contents")
        assert not storage.list_objects_v2(Bucket=bucket_race_b).get("Contents")
