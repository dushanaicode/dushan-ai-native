from contextlib import closing, contextmanager
from functools import partial
from unittest.mock import Mock, patch
from uuid import uuid4

import pytest
from botocore.exceptions import BotoCoreError, ClientError

from module_infra.framework.file.core.client.s3.s3_service_factory import S3ServiceFactory


def _versions(client, bucket):
    pages = client.get_paginator("list_object_versions").paginate(Bucket=bucket)
    return {
        (entry["Key"], entry["VersionId"])
        for page in pages
        for group in ("Versions", "DeleteMarkers")
        if group in page
        for entry in page[group]
    }


def _verify_bucket(client, bucket, tags):
    if client.get_bucket_tagging(Bucket=bucket)["TagSet"] != tags:
        raise RuntimeError("MINIO_BUCKET_OWNER_MISMATCH")
    if client.get_bucket_versioning(Bucket=bucket).get("Status") != "Enabled":
        raise RuntimeError("MINIO_VERSIONING_REQUIRED")


def _create_bucket(client, bucket, tags):
    # 部分兼容服务对已有同属桶也可能返回创建成功，先拒绝已存在的桶。
    try:
        client.head_bucket(Bucket=bucket)
    except ClientError as error:
        if error.response["ResponseMetadata"]["HTTPStatusCode"] != 404:
            raise
    else:
        raise RuntimeError("MINIO_BUCKET_ALREADY_EXISTS")
    client.create_bucket(Bucket=bucket)
    if _versions(client, bucket):
        raise RuntimeError("MINIO_BUCKET_NOT_EMPTY")
    client.put_bucket_versioning(Bucket=bucket, VersioningConfiguration={"Status": "Enabled"})
    client.put_bucket_tagging(Bucket=bucket, Tagging={"TagSet": tags})
    _verify_bucket(client, bucket, tags)


def _cleanup(client, registered, tags):
    # 先核对所有桶的全部页，后一个桶的异常也必须阻止前一个桶的删除。
    snapshots = {}
    for bucket, owned in registered.items():
        _verify_bucket(client, bucket, tags)
        current = _versions(client, bucket)
        if not current.issubset(owned):
            raise RuntimeError("MINIO_FOREIGN_OBJECT")
        snapshots[bucket] = current
    for bucket, versions in snapshots.items():
        _verify_bucket(client, bucket, tags)
        for key, version in versions:
            client.delete_object(Bucket=bucket, Key=key, VersionId=version)
        _verify_bucket(client, bucket, tags)
        if _versions(client, bucket):
            raise RuntimeError("MINIO_BUCKET_NOT_EMPTY")
        client.delete_bucket(Bucket=bucket)


@contextmanager
def isolated_buckets(storage, *labels):
    """只登记成功写入的版本及删除标记。整组建桶完成前不执行任何删除。"""
    run = uuid4().hex
    tags = [{"Key": "test-run", "Value": run}]
    registered = {}
    factory = S3ServiceFactory.create_client

    def record(operation, **params):
        bucket = params["Bucket"]
        owned = registered[bucket]
        if "VersionId" in params:
            # 仅允许按本轮写入回执移除指定版本，普通删除产生的标记也要登记。
            try:
                _verify_bucket(storage, bucket, tags)
                if (params["Key"], params["VersionId"]) not in owned:
                    raise RuntimeError("MINIO_FOREIGN_OBJECT")
                return operation(**params)
            except (BotoCoreError, ClientError):
                raise RuntimeError("MINIO_OBJECT_CLEANUP_FAILED") from None
        result = operation(**params)
        version = result.get("VersionId")
        if version in (None, "", "null"):
            raise RuntimeError("MINIO_VERSION_MISSING")
        owned.add((params["Key"], version))
        return result

    def observe(config):
        client = factory(config)
        if config.bucket in registered:
            client.put_object = partial(record, client.put_object)
            client.delete_object = partial(record, client.delete_object)
        return client

    with closing(storage):
        try:
            for label in labels:
                bucket = f"{label}-{run}"
                _create_bucket(storage, bucket, tags)
                registered[bucket] = set()
        except (BotoCoreError, ClientError):
            raise RuntimeError(f"MINIO_SETUP_FAILED run={run}") from None

        try:
            with (
                patch.object(S3ServiceFactory, "create_client", staticmethod(observe)),
                patch.object(storage, "put_object", partial(record, storage.put_object)),
                patch.object(storage, "delete_object", partial(record, storage.delete_object)),
            ):
                yield tuple(registered)
        finally:
            try:
                _cleanup(storage, registered, tags)
            except (BotoCoreError, ClientError):
                raise RuntimeError(f"MINIO_CLEANUP_FAILED run={run}") from None


def _storage():
    client = Mock()
    client.head_bucket.side_effect = ClientError(
        {"ResponseMetadata": {"HTTPStatusCode": 404}, "Error": {"Code": "404"}}, "HeadBucket"
    )
    client.get_bucket_tagging.side_effect = lambda **_: client.put_bucket_tagging.call_args.kwargs[
        "Tagging"
    ]
    client.get_bucket_versioning.return_value = {"Status": "Enabled"}
    client.get_paginator.return_value.paginate.return_value = [{}]
    return client


@pytest.mark.unit
@pytest.mark.parametrize("fail_at", [1, 2])
def test_partial_bucket_setup_never_deletes(fail_at):
    client = _storage()
    error = ClientError({"Error": {"Code": "BucketAlreadyExists"}}, "CreateBucket")
    client.create_bucket.side_effect = [{}] * (fail_at - 1) + [error]
    with pytest.raises(RuntimeError, match="MINIO_SETUP_FAILED"):
        with isolated_buckets(client, "first", "second"):
            pytest.fail("建桶失败后不应进入测试")
    assert client.create_bucket.call_count == fail_at
    client.delete_object.assert_not_called()
    client.delete_bucket.assert_not_called()
    client.close.assert_called_once()


@pytest.mark.unit
@pytest.mark.parametrize("foreign", ["key", "version", "marker", "owner"])
def test_foreign_object_or_changed_owner_blocks_all_deletes(foreign):
    client = _storage()
    client.put_object.return_value = {"VersionId": "mine"}
    expected = "MINIO_BUCKET_OWNER_MISMATCH" if foreign == "owner" else "MINIO_FOREIGN_OBJECT"
    with pytest.raises(RuntimeError, match=expected):
        with isolated_buckets(client, "first", "second") as (first, second):
            for bucket in (first, second):
                client.put_object(Bucket=bucket, Key="same", Body=b"test", IfNoneMatch="*")
            own = {"Versions": [{"Key": "same", "VersionId": "mine"}]}
            other = {
                "DeleteMarkers" if foreign == "marker" else "Versions": [
                    {"Key": "different" if foreign == "key" else "same", "VersionId": "other"}
                ]
            }
            client.get_paginator.return_value.paginate.side_effect = [[own], [own, other]]
            if foreign == "owner":
                client.get_bucket_tagging.side_effect = None
                client.get_bucket_tagging.return_value = {"TagSet": []}
    client.delete_object.assert_not_called()
    client.delete_bucket.assert_not_called()
    client.close.assert_called_once()


@pytest.mark.unit
def test_cleanup_removes_only_registered_versions_and_delete_markers():
    client = _storage()
    sdk = Mock()
    sdk.put_object.return_value = {"VersionId": "written"}
    sdk.delete_object.return_value = {"VersionId": "marker", "DeleteMarker": True}
    with patch.object(S3ServiceFactory, "create_client", return_value=sdk):
        with isolated_buckets(client, "files") as (bucket,):
            config = Mock(bucket=bucket)
            app = S3ServiceFactory.create_client(config)
            app.put_object(Bucket=bucket, Key="a", Body=b"x", IfNoneMatch="*")
            app.delete_object(Bucket=bucket, Key="a")
            client.get_paginator.return_value.paginate.side_effect = [
                [
                    {"Versions": [{"Key": "a", "VersionId": "written"}]},
                    {"DeleteMarkers": [{"Key": "a", "VersionId": "marker"}]},
                ],
                [{}],
            ]
    assert {call.kwargs["VersionId"] for call in client.delete_object.call_args_list} == {
        "written",
        "marker",
    }
    client.delete_bucket.assert_called_once_with(Bucket=bucket)
    client.close.assert_called_once()


@pytest.mark.unit
def test_partial_copy_cleanup_requires_a_matching_version_receipt():
    client = _storage()
    client.put_object.return_value = {"VersionId": "mine"}
    with isolated_buckets(client, "files") as (bucket,):
        client.put_object(Bucket=bucket, Key="a", Body=b"x", IfNoneMatch="*")
        with pytest.raises(RuntimeError, match="MINIO_FOREIGN_OBJECT"):
            client.delete_object(Bucket=bucket, Key="a", VersionId="other")
        client.delete_object(Bucket=bucket, Key="a", VersionId="mine")
    client.delete_object.assert_called_once_with(Bucket=bucket, Key="a", VersionId="mine")


@pytest.mark.unit
def test_bucket_cleanup_error_is_visible_without_provider_text():
    client = _storage()
    client.delete_bucket.side_effect = ClientError(
        {"Error": {"Code": "AccessDenied", "Message": "provider details"}}, "DeleteBucket"
    )
    with pytest.raises(RuntimeError, match="MINIO_CLEANUP_FAILED") as caught:
        with isolated_buckets(client, "files"):
            pass
    assert "provider details" not in str(caught.value)
    client.close.assert_called_once()
