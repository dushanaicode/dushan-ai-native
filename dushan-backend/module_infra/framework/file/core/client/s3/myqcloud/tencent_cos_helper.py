from __future__ import annotations

import asyncio

import boto3
from botocore.client import BaseClient
from botocore.config import Config as BotoConfig
from botocore.exceptions import ClientError

from module_infra.framework.file.core.client.s3.s3_file_client_config import S3FileClientConfig
from module_infra.framework.file.core.client.s3.standard_s3_helper import StandardS3Helper


class TencentCosHelper:
    """腾讯云COS辅助类，提供COS专用的客户端初始化和上传操作"""

    @staticmethod
    def _require_region(config: S3FileClientConfig) -> str:
        if not isinstance(config.region, str) or not config.region.strip():
            raise ValueError("腾讯云 COS 配置必须显式指定 region")
        return config.region.strip()

    @staticmethod
    def _require_virtual_host_style(config: S3FileClientConfig) -> None:
        if config.enable_path_style_access:
            raise ValueError("腾讯云 COS 仅支持虚拟主机风格访问，不支持启用 PathStyle")

    @staticmethod
    def build_domain(config: S3FileClientConfig) -> str:
        """按显式 endpoint 与虚拟主机风格构建腾讯云COS访问域名"""
        TencentCosHelper._require_region(config)
        TencentCosHelper._require_virtual_host_style(config)
        return StandardS3Helper.build_addressing_domain(
            config.endpoint, config.bucket, path_style=False
        )

    @staticmethod
    def build_endpoint(endpoint: str) -> str:
        """保留显式配置的 endpoint，仅规范协议前缀，不私自改写主机名"""
        return StandardS3Helper.build_endpoint(endpoint)

    @staticmethod
    def create_client(config: S3FileClientConfig) -> BaseClient:
        """创建腾讯云COS客户端"""
        TencentCosHelper._require_virtual_host_style(config)
        region = TencentCosHelper._require_region(config)
        endpoint = TencentCosHelper.build_endpoint(config.endpoint)
        boto_client_config = BotoConfig(
            s3={"addressing_style": "virtual"},
            signature_version="s3",
            retries={"max_attempts": 3, "mode": "standard"},
        )
        client = boto3.client(
            "s3",
            endpoint_url=endpoint,
            aws_access_key_id=config.access_key,
            aws_secret_access_key=config.access_secret,
            region_name=region,
            config=boto_client_config,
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
        """上传文件到腾讯云COS，处理特殊错误情况"""
        try:
            await asyncio.to_thread(
                client.put_object, Bucket=bucket, Key=key, Body=content, ContentType=file_type
            )
        except ClientError as e:
            error_code = e.response.get("Error", {}).get("Code")
            error_message = e.response.get("Error", {}).get("Message", "")
            if error_code == "PathStyleDomainForbidden":
                raise IOError(
                    "腾讯云COS错误: 必须使用虚拟主机风格访问，请检查配置和客户端初始化方式"
                ) from e
            else:
                raise IOError(error_message) from e
