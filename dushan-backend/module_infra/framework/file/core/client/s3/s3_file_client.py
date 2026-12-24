import asyncio
import hashlib
from functools import partial
from typing import Never
from urllib.parse import quote

from botocore.exceptions import BotoCoreError, ClientError, ParamValidationError
from loguru import logger

from framework.common.utils import AsyncioUtils, CleanupUtils
from module_infra.framework.file.core.client.abstract_file_client import AbstractFileClient
from module_infra.framework.file.core.client.file_client import CopyResult
from module_infra.framework.file.core.client.s3.s3_service_factory import S3ServiceFactory


class S3FileClient(AbstractFileClient):
    _SINGLE_PUT_COPY_LIMIT: int = 5 * 1024 * 1024
    _MULTIPART_COPY_PART_SIZE: int = 8 * 1024 * 1024

    def __init__(self, identifier, config):
        super().__init__(identifier, config)
        self.sync_client = None

    async def do_init(self):
        self.domain = (self.config.domain or S3ServiceFactory.build_domain(self.config)).rstrip("/")
        self.sync_client = await self._call(S3ServiceFactory.create_client, self.config)

    def public_url_prefix(self) -> str:
        return f"{self.domain}/"

    @staticmethod
    async def _call(callback, *args, **kwargs):
        return await AsyncioUtils.run_cancellation_shielded(
            asyncio.to_thread(callback, *args, **kwargs)
        )

    async def upload(self, path, content, file_type=None):
        path = self.key(path)
        try:
            result = await self._call(
                self.sync_client.put_object,
                Bucket=self.config.bucket,
                Key=path,
                Body=content,
                ContentType="application/octet-stream" if file_type is None else file_type,
                ContentLength=len(content),
                IfNoneMatch="*",
            )
        except ClientError as error:
            self._raise_conditional_write_error(error, path)
        url = self.domain + "/" + quote(path, safe="/")
        # 无版本桶和暂停版本控制的桶可能复用相同 ETag，不能按键或内容补偿。
        version = result.get("VersionId")
        if version in (None, "", "null"):
            return url, None
        return url, partial(self._delete_version, path, version)

    async def _delete_version(self, path: str, version: str) -> None:
        await self._call(
            self.sync_client.delete_object,
            Bucket=self.config.bucket,
            Key=path,
            VersionId=version,
        )

    async def delete(self, path):
        await self._call(
            self.sync_client.delete_object, Bucket=self.config.bucket, Key=self.key(path)
        )

    async def get_content(self, path):
        return await self._call(self._read, self.key(path))

    def _read(self, path):
        response = self.sync_client.get_object(Bucket=self.config.bucket, Key=path)
        try:
            return response["Body"].read()
        finally:
            response["Body"].close()

    async def presign_get_url(self, path, expiration_seconds=None):
        return await self._call(
            self.sync_client.generate_presigned_url,
            "get_object",
            Params={"Bucket": self.config.bucket, "Key": self.key(path)},
            ExpiresIn=3600 if expiration_seconds is None else expiration_seconds,
            HttpMethod="GET",
        )

    async def list_objects(self, prefix="", delimiter="/", marker=None, max_keys=1000):
        if isinstance(max_keys, bool) or not isinstance(max_keys, int) or not 1 <= max_keys <= 1000:
            raise ValueError("max_keys 必须是 1 到 1000 之间的整数")
        if marker is not None:
            if not isinstance(marker, str) or (marker != "" and not marker.strip()):
                raise ValueError("目录续页游标格式无效")
        request_kwargs = {
            "Bucket": self.config.bucket,
            "Prefix": self.key(prefix) if prefix else "",
            "Delimiter": delimiter,
            "MaxKeys": max_keys,
        }
        if marker:
            request_kwargs["ContinuationToken"] = marker
        result = await self._call(self.sync_client.list_objects_v2, **request_kwargs)
        is_truncated = result["IsTruncated"]
        if not isinstance(is_truncated, bool):
            raise ValueError("对象存储分页响应缺少有效的截断标记")
        if is_truncated:
            if (
                "NextContinuationToken" not in result
                or not isinstance(result["NextContinuationToken"], str)
                or not result["NextContinuationToken"]
            ):
                raise ValueError("对象存储分页响应已截断但缺少有效的续页标识")
            next_marker = result["NextContinuationToken"]
        elif "NextContinuationToken" in result:
            if not isinstance(result["NextContinuationToken"], str):
                raise ValueError("对象存储分页响应续页标识格式无效")
            next_marker = result["NextContinuationToken"]
        else:
            next_marker = ""
        return {
            "files": [
                {
                    "key": row["Key"],
                    "name": row["Key"].rsplit("/", 1)[-1],
                    "size": row["Size"],
                    "lastModified": row["LastModified"].isoformat(),
                }
                for row in result.get("Contents", [])
                if not row["Key"].endswith("/")
            ],
            "directories": [
                {"prefix": row["Prefix"], "name": row["Prefix"].rstrip("/").rsplit("/", 1)[-1]}
                for row in result.get("CommonPrefixes", [])
            ],
            "isTruncated": is_truncated,
            "nextMarker": next_marker,
        }

    @staticmethod
    def _http_status(error: ClientError) -> int | None:
        response = error.response
        if "ResponseMetadata" in response and "HTTPStatusCode" in response["ResponseMetadata"]:
            return response["ResponseMetadata"]["HTTPStatusCode"]
        return None

    @staticmethod
    def _error_code(error: ClientError) -> str | None:
        response = error.response
        if "Error" in response and "Code" in response["Error"]:
            return response["Error"]["Code"]
        return None

    @classmethod
    def _raise_conditional_write_error(cls, error: ClientError, target_key: str) -> Never:
        status = cls._http_status(error)
        code = cls._error_code(error)
        if status in {409, 412} or code in {"PreconditionFailed", "ConditionalRequestConflict"}:
            raise FileExistsError(target_key) from error
        if status == 501 or code in {
            "NotImplemented",
            "XNotImplemented",
            "InvalidArgument",
            "InvalidRequest",
        }:
            raise NotImplementedError(
                "当前对象存储后端不支持条件排他写入，拒绝可能覆盖目标的操作"
            ) from error
        raise error

    async def _check_version(self, key: str, version: str) -> None:
        head = await self._call(self.sync_client.head_object, Bucket=self.config.bucket, Key=key)
        if head.get("VersionId") != version:
            raise FileExistsError("复制对象版本已变更，保留待核")

    async def copy_if_absent(self, source_key: str, target_key: str) -> CopyResult:
        source_norm = self.key(source_key)
        target_norm = self.key(target_key)
        if source_norm == target_norm:
            raise ValueError("目标不能与源对象相同")
        try:
            source_version, result = await self._call(
                self._copy_if_absent, source_norm, target_norm
            )
        except (FileNotFoundError, FileExistsError):
            raise
        except (asyncio.CancelledError, BotoCoreError, ClientError, OSError):
            # 响应丢失时不能用随后查到的当前版本补造写入凭据。
            logger.warning(
                "S3 复制结果待核：config_id={}，path_sha256={}，reason=copy_unconfirmed",
                self._id,
                hashlib.sha256(target_norm.encode()).hexdigest(),
            )
            raise
        target_version = result.get("VersionId")
        if target_version in (None, "", "null"):
            logger.warning(
                "S3 复制目标保留待核：config_id={}，path_sha256={}，reason=no_target_version",
                self._id,
                hashlib.sha256(target_norm.encode()).hexdigest(),
            )
            raise NotImplementedError("复制目标缺少独立版本，保留待核")

        async def remove_copy_side(key: str, version: str) -> None:
            await self._check_version(source_norm, source_version)
            await self._check_version(target_norm, target_version)
            await self._delete_version(key, version)

        return (
            partial(remove_copy_side, target_norm, target_version),
            partial(remove_copy_side, source_norm, source_version),
        )

    def _copy_if_absent(self, source_key: str, target_key: str) -> tuple[str, dict]:
        try:
            self.sync_client.head_object(Bucket=self.config.bucket, Key=target_key)
        except ClientError as error:
            if self._http_status(error) != 404:
                raise
        else:
            raise FileExistsError(target_key)

        try:
            head = self.sync_client.head_object(Bucket=self.config.bucket, Key=source_key)
        except ClientError as error:
            if self._http_status(error) == 404:
                raise FileNotFoundError(source_key) from error
            raise

        source_version = head.get("VersionId")
        if source_version in (None, "", "null"):
            logger.warning(
                "S3 改名源保留待核：config_id={}，path_sha256={}，reason=no_source_version",
                self._id,
                hashlib.sha256(source_key.encode()).hexdigest(),
            )
            raise NotImplementedError("源对象缺少独立版本，无法安全退役，保留待核")
        content_length = head["ContentLength"]
        content_type = (
            head["ContentType"]
            if "ContentType" in head and head["ContentType"]
            else "application/octet-stream"
        )
        source_etag = head["ETag"] if "ETag" in head else None

        if content_length <= self._SINGLE_PUT_COPY_LIMIT:
            get_params = {
                "Bucket": self.config.bucket,
                "Key": source_key,
                "VersionId": source_version,
            }
            if source_etag is not None:
                get_params["IfMatch"] = source_etag
            response = self.sync_client.get_object(**get_params)
            try:
                body = response["Body"].read()
            finally:
                response["Body"].close()
            try:
                result = self.sync_client.put_object(
                    Bucket=self.config.bucket,
                    Key=target_key,
                    Body=body,
                    ContentType=content_type,
                    ContentLength=len(body),
                    IfNoneMatch="*",
                )
            except (ParamValidationError, TypeError) as error:
                raise NotImplementedError("当前对象存储客户端不支持条件排他写入") from error
            except ClientError as error:
                self._raise_conditional_write_error(error, target_key)
            return source_version, result

        mpu = self.sync_client.create_multipart_upload(
            Bucket=self.config.bucket, Key=target_key, ContentType=content_type
        )
        upload_id = mpu["UploadId"]
        parts: list[dict[str, object]] = []
        completing = False
        try:
            part_number = 1
            offset = 0
            while offset < content_length:
                end = min(offset + self._MULTIPART_COPY_PART_SIZE - 1, content_length - 1)
                copy_params: dict[str, object] = {
                    "Bucket": self.config.bucket,
                    "Key": target_key,
                    "UploadId": upload_id,
                    "PartNumber": part_number,
                    "CopySource": {
                        "Bucket": self.config.bucket,
                        "Key": source_key,
                        "VersionId": source_version,
                    },
                    "CopySourceRange": f"bytes={offset}-{end}",
                }
                if source_etag is not None:
                    copy_params["CopySourceIfMatch"] = source_etag
                part_result = self.sync_client.upload_part_copy(**copy_params)
                parts.append(
                    {"PartNumber": part_number, "ETag": part_result["CopyPartResult"]["ETag"]}
                )
                offset = end + 1
                part_number += 1
            completing = True
            result = self.sync_client.complete_multipart_upload(
                Bucket=self.config.bucket,
                Key=target_key,
                UploadId=upload_id,
                MultipartUpload={"Parts": parts},
                IfNoneMatch="*",
            )
            return source_version, result
        except BaseException as error:
            try:
                self.sync_client.abort_multipart_upload(
                    Bucket=self.config.bucket, Key=target_key, UploadId=upload_id
                )
            except (BotoCoreError, ClientError, OSError):
                logger.warning(
                    "中止 S3 分段复制失败待核：config_id={}，path_sha256={}",
                    self._id,
                    hashlib.sha256(target_key.encode()).hexdigest(),
                )
            if completing:
                if isinstance(error, (ParamValidationError, TypeError)):
                    raise NotImplementedError("当前对象存储客户端不支持条件排他写入") from error
                if isinstance(error, ClientError):
                    self._raise_conditional_write_error(error, target_key)
            raise

    async def rename(self, old_key, new_key):
        old_key, new_key = self.key(old_key), self.key(new_key)
        if old_key == new_key or (old_key.endswith("/") and new_key.startswith(old_key)):
            raise ValueError("目标不能位于源目录内")
        keys = (
            await self._call(self._rename_keys, old_key, new_key)
            if old_key.endswith("/")
            else [old_key]
        )
        staged: list[CopyResult] = []
        try:
            for key in keys:
                staged.append(await self.copy_if_absent(key, new_key + key[len(old_key) :]))
        except BaseException as error:
            for rollback, _ in reversed(staged):
                cleanup_error, cancellation = await CleanupUtils.run_cancellation_safe_cleanup(
                    rollback, "撤销 S3 改名复制"
                )
                if cleanup_error is not None:
                    logger.warning(
                        "S3 改名目标保留待核：config_id={}，path_sha256={}，reason=cleanup_failed",
                        self._id,
                        hashlib.sha256(new_key.encode()).hexdigest(),
                    )
                if cancellation is not None:
                    raise cancellation from error
            raise
        # 一旦开始退役，目标可能已经是唯一副本，后续失败不得撤销目标。
        try:
            for _, retire in reversed(staged):
                await retire()
        except BaseException:
            logger.warning(
                "S3 改名源保留待核：config_id={}，path_sha256={}，reason=retirement_failed",
                self._id,
                hashlib.sha256(old_key.encode()).hexdigest(),
            )
            raise

    def _rename_keys(self, old_key: str, new_key: str) -> list[str]:
        pages = self.sync_client.get_paginator("list_objects_v2").paginate(
            Bucket=self.config.bucket, Prefix=old_key
        )
        keys = [row["Key"] for page in pages for row in page.get("Contents", [])]
        if not keys:
            raise FileNotFoundError(old_key)
        destination = self.sync_client.list_objects_v2(
            Bucket=self.config.bucket, Prefix=new_key, MaxKeys=1
        )
        if destination.get("Contents"):
            raise FileExistsError(new_key)
        return keys

    async def close(self):
        if self.sync_client is not None:
            await self._call(self.sync_client.close)
            self.sync_client = None
