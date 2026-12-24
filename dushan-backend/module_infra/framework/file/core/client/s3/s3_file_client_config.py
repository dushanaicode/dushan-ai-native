from __future__ import annotations

from typing import Any
from urllib.parse import urlsplit

from pydantic import Field, field_validator, model_validator
from pydantic_core import PydanticCustomError
from typing_extensions import Self

from framework.common.validator import URL, NotBlank, validate_field
from module_infra.framework.file.core.client.file_client_config import FileClientConfig

ENDPOINT_QINIU: str = "qiniucs.com"
ENDPOINT_ALIYUN: str = "aliyuncs.com"
ENDPOINT_TENCENT: str = "myqcloud.com"
ENDPOINT_VOLCES: str = "volces.com"
ENDPOINT_HUAWEI: str = "hwclouds.com"
ENDPOINT_MINIO: str = "minio"


class S3FileClientConfig(FileClientConfig):
    """
    S3 文件客户端的配置类
    支持各种兼容S3协议的云存储服务:

    1. AWS S3: 亚马逊对象存储
    2. 阿里云OSS: 阿里云对象存储服务
    3. 腾讯云COS: 腾讯云对象存储
    4. 七牛云: 七牛云对象存储
    5. 华为云OBS: 华为云对象存储
    6. 火山引擎TOS: 字节跳动火山引擎对象存储
    7. MinIO: 开源对象存储

    各云存储服务的相关文档:

    * 自定义域名
    * 1. MinIO：
    * 2. 阿里云：https://help.aliyun.com/document_detail/31836.html
    * 3. 腾讯云：https://cloud.tencent.com/document/product/436/11142
    * 4. 七牛云：https://developer.qiniu.com/kodo/8556/set-the-custom-source-domain-name
    * 5. 华为云：https://support.huaweicloud.com/usermanual-obs/obs_03_0032.html
    * 6. 火山云：https://www.volcengine.com/docs/6349/128983

    * 节点地址
    * 1. MinIO：
    * 2. 阿里云：https://help.aliyun.com/document_detail/31837.html
    * 3. 腾讯云：https://cloud.tencent.com/document/product/436/6224
    * 4. 七牛云：https://developer.qiniu.com/kodo/4088/s3-access-domainname
    * 5. 华为云：https://console.huaweicloud.com/apiexplorer/#/endpoint/OBS
    * 6. 火山云：https://www.volcengine.com/docs/6349/107356

    * 访问 Key
    * 1. MinIO：
    * 2. 阿里云：https://ram.console.aliyun.com/manage/ak
    * 3. 腾讯云：https://console.cloud.tencent.com/cam/capi
    * 4. 七牛云：https://portal.qiniu.com/user/key
    * 5. 华为云：https://console.huaweicloud.com/iam/?region=cn-north-4&locale=zh-cn#/mine/accessKey
    * 6. 火山云：https://console.volcengine.com/iam/keymanage/
    """

    endpoint: str = Field(
        ...,
        description="节点地址 (例如 's3.us-west-2.amazonaws.com' 或 'oss-cn-hangzhou.aliyuncs.com')",
    )
    bucket: str = Field(..., description="存储 Bucket")
    access_key: str = Field(..., description="访问 Key")
    access_secret: str = Field(..., description="访问 Secret")
    region: str = Field(..., description="访问 region（对象存储签名与路由必填）")
    domain: str | None = Field(None, description="自定义域名 (可选)")
    enable_path_style_access: bool = Field(
        False, description="是否启用 PathStyle 风格访问 (默认为虚拟主机风格)"
    )

    @field_validator("endpoint", mode="before")
    @classmethod
    def _validate_endpoint(cls, v: Any) -> Any:
        checked = validate_field(
            "validation.infra.file.endpoint_required",
            NotBlank.require_not_blank,
            field_name="endpoint",
            value=v,
            error_msg="endpoint 不能为空",
        )
        stripped = checked.strip()
        if (
            any(char.isspace() or ord(char) < 32 or ord(char) == 127 for char in stripped)
            or "\\" in stripped
        ):
            raise PydanticCustomError("validation.infra.file.endpoint_format", "endpoint 格式无效")
        if "://" in stripped:
            scheme, rest = stripped.split("://", 1)
            lower_scheme = scheme.lower()
            if lower_scheme not in {"http", "https"}:
                raise PydanticCustomError(
                    "validation.infra.file.endpoint_scheme", "endpoint 协议仅支持 http 或 https"
                )
            normalized = f"{lower_scheme}://{rest}"
            probe = normalized
        else:
            normalized = stripped
            probe = f"https://{stripped}"
        parts = urlsplit(probe)
        try:
            _ = parts.port
        except ValueError as error:
            raise PydanticCustomError(
                "validation.infra.file.endpoint_port", "endpoint 端口格式无效"
            ) from error
        if not parts.hostname:
            raise PydanticCustomError("validation.infra.file.endpoint_host", "endpoint 主机名无效")
        if (
            parts.username is not None
            or parts.password is not None
            or parts.query
            or parts.fragment
        ):
            raise PydanticCustomError(
                "validation.infra.file.endpoint_components",
                "endpoint 不能包含认证信息、查询参数或片段",
            )
        if parts.path.rstrip("/") != "":
            raise PydanticCustomError(
                "validation.infra.file.endpoint_path", "endpoint 不能包含路径"
            )
        return normalized

    @field_validator("bucket", mode="before")
    @classmethod
    def _validate_bucket(cls, v: Any) -> Any:
        checked = validate_field(
            "validation.infra.file.bucket_required",
            NotBlank.require_not_blank,
            field_name="bucket",
            value=v,
            error_msg="bucket 不能为空",
        )
        return checked.strip()

    @field_validator("access_key", mode="before")
    @classmethod
    def _validate_access_key(cls, v: Any) -> Any:
        return validate_field(
            "validation.infra.file.access_key_required",
            NotBlank.require_not_blank,
            field_name="access_key",
            value=v,
            error_msg="access_key 不能为空",
        )

    @field_validator("access_secret", mode="before")
    @classmethod
    def _validate_access_secret(cls, v: Any) -> Any:
        return validate_field(
            "validation.infra.file.access_secret_required",
            NotBlank.require_not_blank,
            field_name="access_secret",
            value=v,
            error_msg="access_secret 不能为空",
        )

    @field_validator("region", mode="before")
    @classmethod
    def _validate_region(cls, v: Any) -> Any:
        checked = validate_field(
            "validation.infra.file.region_required",
            NotBlank.require_not_blank,
            field_name="region",
            value=v,
            error_msg="region 不能为空",
        )
        return checked.strip()

    @field_validator("domain", mode="before")
    @classmethod
    def _validate_domain(cls, v: Any) -> Any:
        if v is None:
            return None
        if isinstance(v, str) and v.strip() == "":
            return None
        validate_field(
            "validation.infra.file.domain_url",
            URL.require_url,
            field_name="domain",
            value=v,
            error_msg="domain 必须是 URL 格式",
        )
        return v.strip()

    @staticmethod
    def _extract_endpoint_hostname(endpoint: str) -> str:
        stripped = endpoint.strip()
        probe = stripped if "://" in stripped else f"https://{stripped}"
        hostname = urlsplit(probe).hostname
        if not hostname:
            raise PydanticCustomError("validation.infra.file.endpoint_host", "endpoint 主机名无效")
        return hostname.lower().rstrip(".")

    @classmethod
    def detect_provider_from_endpoint(cls, endpoint: str) -> str:
        """按解析后的规范主机名精确识别对象存储服务商，避免子串误判自建域名。"""
        host = cls._extract_endpoint_hostname(endpoint)
        if host == ENDPOINT_ALIYUN or host.endswith(f".{ENDPOINT_ALIYUN}"):
            return "aliyun"
        if host == ENDPOINT_TENCENT or host.endswith(f".{ENDPOINT_TENCENT}"):
            return "tencent"
        if (
            host == ENDPOINT_VOLCES
            or host.endswith(f".{ENDPOINT_VOLCES}")
            or host.startswith("tos-s3.")
            or host.startswith("tos-s3-")
        ):
            return "volcano"
        if (
            host == ENDPOINT_HUAWEI
            or host.endswith(f".{ENDPOINT_HUAWEI}")
            or host == "myhuaweicloud.com"
            or host.endswith(".myhuaweicloud.com")
            or host.startswith("obs.")
        ):
            return "huawei"
        if host == ENDPOINT_QINIU or host.endswith(f".{ENDPOINT_QINIU}"):
            return "qiniu"
        if ENDPOINT_MINIO in host:
            return "minio"
        return "standard"

    def requires_virtual_host_style(self) -> bool:
        """判断当前 endpoint 对应的云厂商是否仅支持虚拟主机风格访问。"""
        return self.detect_provider_from_endpoint(self.endpoint) in {
            "aliyun",
            "tencent",
            "volcano",
            "huawei",
        }

    @model_validator(mode="after")
    def validate_provider_addressing(self) -> "Self":
        """校验仅支持虚拟主机风格的云对象存储配置不得启用 PathStyle。"""
        if self.enable_path_style_access and self.requires_virtual_host_style():
            raise PydanticCustomError(
                "validation.infra.file.path_style_unsupported",
                "当前对象存储服务仅支持虚拟主机风格访问，不支持启用 PathStyle",
            )
        return self

    @model_validator(mode="after")
    def validate_qiniu_domain(self) -> "Self":
        """
        在字段验证后执行：如果是七牛云endpoint，则domain不能为空。
        """
        if (
            self.endpoint
            and self.detect_provider_from_endpoint(self.endpoint) == "qiniu"
            and not self.domain
        ):
            raise PydanticCustomError(
                "validation.infra.file.qiniu_domain",
                f"对于七牛云 (endpoint 包含 '{ENDPOINT_QINIU}'), domain 不能为空且必须是有效的 URL",
            )
        return self
