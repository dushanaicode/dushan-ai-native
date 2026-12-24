from __future__ import annotations

import asyncio

import boto3
from botocore.client import BaseClient
from botocore.exceptions import ClientError

from module_infra.framework.file.core.client.s3.s3_file_client_config import S3FileClientConfig
from module_infra.framework.file.core.client.s3.standard_s3_helper import StandardS3Helper


class VolcanoTosHelper:
    """火山云TOS辅助类，提供TOS专用的客户端初始化和上传操作"""

    @staticmethod
    def _require_region(config: S3FileClientConfig) -> str:
        if not isinstance(config.region, str) or not config.region.strip():
            raise ValueError("火山云 TOS 配置必须显式指定 region")
        return config.region.strip()

    @staticmethod
    def _require_virtual_host_style(config: S3FileClientConfig) -> None:
        if config.enable_path_style_access:
            raise ValueError("火山云 TOS 仅支持虚拟主机风格访问，不支持启用 PathStyle")

    @staticmethod
    def build_domain(config: S3FileClientConfig) -> str:
        """根据显式虚拟主机风格构建火山云TOS访问域名"""
        VolcanoTosHelper._require_region(config)
        VolcanoTosHelper._require_virtual_host_style(config)
        return StandardS3Helper.build_addressing_domain(
            config.endpoint, config.bucket, path_style=False
        )

    @staticmethod
    def build_endpoint(endpoint: str) -> str:
        """确保endpoint格式正确并添加协议前缀"""
        return StandardS3Helper.build_endpoint(endpoint)

    @staticmethod
    def create_client(config: S3FileClientConfig) -> BaseClient:
        """创建火山云TOS客户端"""
        VolcanoTosHelper._require_virtual_host_style(config)
        endpoint = VolcanoTosHelper.build_endpoint(config.endpoint)
        region = VolcanoTosHelper._require_region(config)
        s3_config = boto3.session.Config(
            s3={
                "addressing_style": "virtual",
                "payload_signing_enabled": False,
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
        """上传文件到火山云TOS，处理特殊错误情况"""
        try:
            await asyncio.to_thread(
                client.put_object, Bucket=bucket, Key=key, Body=content, ContentType=file_type
            )
        except ClientError as e:
            error_code = e.response.get("Error", {}).get("Code")
            error_message = e.response.get("Error", {}).get("Message", "")
            if error_code == "ContentSHA256Mismatch":
                raise IOError(
                    f"火山云TOS SHA256校验失败: {error_message}\n建议尝试升级boto3或使用火山云官方SDK"
                ) from e
            else:
                raise
