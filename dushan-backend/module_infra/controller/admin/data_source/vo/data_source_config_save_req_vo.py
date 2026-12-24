from typing import Annotated, Any

from pydantic import Field, field_validator, model_validator
from pydantic_core import PydanticCustomError

from framework.common.contracts import (
    SnowflakeIdInput,
)
from framework.common.enums import StatusEnum
from framework.common.exception import ConfigurationException
from framework.common.schemas import BaseRequestVO
from framework.common.validator import InEnum, NotEmpty, NotNull, Size, validate_field
from module_infra.definitions.enums.data_source.data_source_type_enum import DataSourceTypeEnum
from module_infra.util.data_source.data_source_utils import DataSourceUtils


class DataSourceConfigSaveReqVO(BaseRequestVO):
    """管理后台 - 数据源配置创建/修改 Request VO"""

    id: Annotated[SnowflakeIdInput | None, Field(None, description="数据源配置编号")]
    name: Annotated[str, Field(..., description="数据源名称")]
    url: Annotated[str | None, Field(None, description="数据源连接URL")]
    status: Annotated[int, Field(..., description="状态，参见 StatusEnum 枚举类")]
    db_type: Annotated[str, Field(..., description="数据库类型")]
    source_type: Annotated[
        int, Field(..., description="数据源类型，参见 DataSourceTypeEnum 枚举类")
    ]
    is_default: Annotated[bool, Field(False, description="是否默认数据源")]
    pool_size: Annotated[int, Field(10, ge=1, description="连接池大小")]
    max_overflow: Annotated[int, Field(20, ge=0, description="最大溢出连接数")]
    pool_recycle: Annotated[int, Field(3600, ge=-1, description="连接最大复用时间（秒）")]
    pool_timeout: Annotated[int, Field(30, gt=0, description="获取连接最大等待时间（秒）")]
    echo: Annotated[bool, Field(False, description="是否开启SQL日志")]
    remark: Annotated[str | None, Field(None, description="备注")]
    model_config = {
        "json_schema_extra": {
            "examples": [
                {
                    "id": "1",
                    "name": "主数据库",
                    "url": "mysql+aiomysql://root:123456@127.0.0.1:3306/test",
                    "status": 1,
                    "dbType": "mysql",
                    "sourceType": 1,
                    "isDefault": True,
                    "poolSize": 10,
                    "maxOverflow": 20,
                    "poolRecycle": 3600,
                    "poolTimeout": 30,
                    "echo": False,
                    "remark": "主数据库配置",
                }
            ]
        }
    }

    @field_validator("name", mode="before")
    @classmethod
    def _validate_name(cls, v: Any) -> Any:
        validate_field(
            "validation.infra.data_source.name_required",
            NotEmpty.require_not_empty,
            field_name="name",
            value=v,
            error_msg="数据源名称不能为空",
        )
        validate_field(
            "validation.infra.data_source.name_length",
            Size.require_size,
            field_name="name",
            value=v,
            min_length=0,
            max_length=100,
            error_msg="数据源名称长度不能超过100个字符",
        )
        return v

    @field_validator("url", mode="before")
    @classmethod
    def _validate_url(cls, v: Any) -> Any:
        if v is None:
            return v
        validate_field(
            "validation.infra.data_source.url_required",
            NotEmpty.require_not_empty,
            field_name="url",
            value=v,
            error_msg="数据源连接URL不能为空",
        )
        validate_field(
            "validation.infra.data_source.url_length",
            Size.require_size,
            field_name="url",
            value=v,
            min_length=0,
            max_length=500,
            error_msg="数据源连接URL长度不能超过500个字符",
        )
        try:
            DataSourceUtils.validate_url(v)
        except ConfigurationException as error:
            raise PydanticCustomError(error.message_key, error.msg) from None
        return v

    @field_validator("status", mode="before")
    @classmethod
    def _validate_status(cls, v: Any) -> Any:
        validate_field(
            "validation.infra.status_required",
            NotNull.require_not_null,
            field_name="status",
            value=v,
            error_msg="状态不能为空",
        )
        validate_field(
            "validation.infra.data_source.status",
            InEnum.require_in_enum,
            field_name="status",
            value=v,
            enum_class=StatusEnum,
            error_msg="修改状态必须是 {values}",
        )
        return v

    @field_validator("db_type", mode="before")
    @classmethod
    def _validate_db_type(cls, v: Any) -> Any:
        validate_field(
            "validation.infra.data_source.db_type_required",
            NotEmpty.require_not_empty,
            field_name="db_type",
            value=v,
            error_msg="数据库类型不能为空",
        )
        try:
            return DataSourceUtils.validate_db_type(v)
        except ConfigurationException as error:
            raise PydanticCustomError(error.message_key, error.msg) from None

    @field_validator("source_type", mode="before")
    @classmethod
    def _validate_source_type(cls, v: Any) -> Any:
        validate_field(
            "validation.infra.data_source.source_type_required",
            NotNull.require_not_null,
            field_name="source_type",
            value=v,
            error_msg="数据源类型不能为空",
        )
        validate_field(
            "validation.infra.data_source.source_type",
            InEnum.require_in_enum,
            field_name="source_type",
            value=v,
            enum_class=DataSourceTypeEnum,
            error_msg="数据源类型必须是 {values}",
        )
        return v

    @model_validator(mode="after")
    def _validate_consistency(self) -> "DataSourceConfigSaveReqVO":
        if self.is_default and self.status != StatusEnum.ENABLE.code:
            raise PydanticCustomError(
                "validation.infra.data_source.default_disabled",
                "停用状态的数据源不能设为默认数据源",
            )
        if self.url is not None:
            try:
                DataSourceUtils.validate_url_for_db_type(self.url, self.db_type)
            except ConfigurationException as error:
                raise PydanticCustomError(error.message_key, error.msg) from None
        return self
