from __future__ import annotations

import asyncio

import boto3
from botocore.client import BaseClient
from botocore.config import Config as BotoConfig
from botocore.exceptions import ClientError

from module_infra.framework.file.core.client.s3.s3_file_client_config import S3FileClientConfig
from module_infra.framework.file.core.client.s3.standard_s3_helper import StandardS3Helper


class AliyunOssHelper:
    """阿里云OSS辅助类，提供OSS专用的客户端初始化和上传操作"""

    @staticmethod
    def _require_region(config: S3FileClientConfig) -> str:
        if not isinstance(config.region, str) or not config.region.strip():
            raise ValueError("阿里云 OSS 配置必须显式指定 region")
        return config.region.strip()

    @staticmethod
    def _require_virtual_host_style(config: S3FileClientConfig) -> None:
        if config.enable_path_style_access:
            raise ValueError("阿里云 OSS 仅支持虚拟主机风格访问，不支持启用 PathStyle")

    @staticmethod
    def build_domain(config: S3FileClientConfig) -> str:
        """根据显式虚拟主机风格构建阿里云OSS访问域名"""
        AliyunOssHelper._require_region(config)
        AliyunOssHelper._require_virtual_host_style(config)
        return StandardS3Helper.build_addressing_domain(
            config.endpoint, config.bucket, path_style=False
        )

    @staticmethod
    def build_endpoint(endpoint: str) -> str:
        """确保endpoint格式正确并添加协议前缀"""
        return StandardS3Helper.build_endpoint(endpoint)

    @staticmethod
    def create_client(config: S3FileClientConfig) -> BaseClient:
        """创建阿里云OSS客户端"""
        AliyunOssHelper._require_virtual_host_style(config)
        endpoint = AliyunOssHelper.build_endpoint(config.endpoint)
        region = AliyunOssHelper._require_region(config)
        s3_config = BotoConfig(
            s3={
                "addressing_style": "virtual",
                "payload_signing_enabled": False,
                "chunked_encoding": False,
                "use_accelerate_endpoint": False,
                "use_dualstack_endpoint": False,
            },
            signature_version="s3",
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
        """上传文件到阿里云OSS，处理特殊错误情况"""
        try:
            await asyncio.to_thread(
                client.put_object, Bucket=bucket, Key=key, Body=content, ContentType=file_type
            )
        except ClientError as e:
            error_code = e.response.get("Error", {}).get("Code")
            error_message = e.response.get("Error", {}).get("Message", "")
            if "chunked" in error_message.lower() or "sha256" in error_message.lower():
                error_details = f"阿里云OSS不完全兼容AWS S3标准。错误: {error_message}\n建议使用阿里云官方SDK进行上传，或尝试以下解决方案:\n1. 确保boto3版本较新 (pip install boto3 --upgrade)\n2. 文件大小为 {len(content)} 字节，考虑对大文件使用分段上传\n3. 检查endpoint格式 (当前: {client.meta.endpoint_url})"
                raise IOError(error_details) from e
            elif error_code == "InvalidBucketName":
                raise IOError(
                    f"S3 Bucket名称无效: {error_message} - 检查名称格式是否符合规范"
                ) from e
            else:
                raise
