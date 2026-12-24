from __future__ import annotations

import asyncio
from urllib.parse import urlsplit

import boto3
from botocore.client import BaseClient
from botocore.exceptions import ClientError

from module_infra.framework.file.core.client.s3.s3_file_client_config import S3FileClientConfig


class StandardS3Helper:
    """标准S3辅助类，处理标准S3服务或MinIO等其他S3兼容服务"""

    @staticmethod
    def build_addressing_domain(endpoint: str, bucket: str, *, path_style: bool) -> str:
        """按显式访问风格构建 S3 访问域名，不依赖 endpoint 是否带协议猜测。"""
        normalized_endpoint = StandardS3Helper.build_endpoint(endpoint)
        parts = urlsplit(normalized_endpoint)
        if not parts.netloc:
            raise ValueError("endpoint 主机名无效")
        if path_style:
            return f"{parts.scheme}://{parts.netloc}/{bucket}"
        return f"{parts.scheme}://{bucket}.{parts.netloc}"

    @staticmethod
    def build_domain(config: S3FileClientConfig) -> str:
        """根据显式寻址配置构建访问域名"""
        return StandardS3Helper.build_addressing_domain(
            config.endpoint,
            config.bucket,
            path_style=bool(config.enable_path_style_access),
        )

    @staticmethod
    def build_endpoint(endpoint: str) -> str:
        """确保endpoint格式正确并规范协议前缀，不改写主机与端口"""
        stripped = endpoint.strip()
        scheme, sep, rest = stripped.partition("://")
        if sep and scheme.lower() in {"http", "https"}:
            return f"{scheme.lower()}://{rest.rstrip('/')}"
        return f"https://{stripped.rstrip('/')}"

    @staticmethod
    def create_client(config: S3FileClientConfig) -> BaseClient:
        """创建标准S3客户端"""
        endpoint = StandardS3Helper.build_endpoint(config.endpoint)
        if not isinstance(config.region, str) or not config.region.strip():
            raise ValueError("标准 S3 配置必须显式指定 region")
        region = config.region.strip()
        s3_config = boto3.session.Config(
            s3={
                "addressing_style": "path" if config.enable_path_style_access else "virtual",
                "payload_signing_enabled": True,
                "chunked_encoding": False,
                "use_accelerate_endpoint": False,
                "use_dualstack_endpoint": False,
            },
            signature_version="s3v4",
            retries={"max_attempts": 3, "mode": "standard"},
        )
        client = boto3.client(
            "s3",
            endpoint_url=endpoint,
            aws_access_key_id=config.access_key,
            aws_secret_access_key=config.access_secret,
            region_name=region,
            config=s3_config,
        )
        return client

    @staticmethod
    async def upload_file(
        client: BaseClient,
        bucket: str,
        key: str,
        content: bytes,
        file_type: str = "application/octet-stream",
    ) -> None:
        """上传文件到标准S3，处理错误情况"""
        try:
            await asyncio.to_thread(
                client.put_object, Bucket=bucket, Key=key, Body=content, ContentType=file_type
            )
        except ClientError as e:
            error_code = e.response.get("Error", {}).get("Code")
            error_message = e.response.get("Error", {}).get("Message", "")
            if error_code == "SignatureDoesNotMatch":
                raise IOError(f"S3 签名无效: {error_message}") from e
            elif error_code == "InvalidBucketName":
                raise IOError(f"S3 Bucket名称无效: {error_message}") from e
            else:
                raise
