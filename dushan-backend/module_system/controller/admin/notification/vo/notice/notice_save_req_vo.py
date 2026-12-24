from typing import Annotated, Any, ClassVar

from pydantic import Field, ValidationInfo, field_validator
from pydantic_core import PydanticCustomError

from framework.common.contracts import (
    SnowflakeIdInput,
)
from framework.common.enums import StatusEnum, UserTypeEnum
from framework.common.schemas import BaseRequestVO
from framework.common.validator import InEnum, NotBlank, NotEmpty, NotNull, Size, validate_field
from module_system.definitions.enums.notification.notice_type_enum import NoticeTypeEnum
from module_system.definitions.enums.notification.notification_channel_enum import (
    NotificationChannelEnum,
)


class NoticeSaveReqVO(BaseRequestVO):
    """管理后台 - 系统通知创建/修改 Request VO"""

    ALLOWED_USER_TYPES: ClassVar[frozenset[int]] = frozenset(
        {UserTypeEnum.MEMBER.code, UserTypeEnum.ADMIN.code}
    )
    SUPPORTED_CHANNELS: ClassVar[frozenset[str]] = frozenset(
        {
            NotificationChannelEnum.INTERNAL.code,
            NotificationChannelEnum.SMS.code,
            NotificationChannelEnum.MAIL.code,
        }
    )

    id: Annotated[SnowflakeIdInput | None, Field(None, description="通知编号")]
    title: Annotated[str, Field(..., description="通知标题")]
    type: Annotated[int, Field(..., description="通知类型，参见 NoticeTypeEnum 枚举类")]
    user_type: Annotated[int, Field(..., description="用户类型，参见 UserTypeEnum 枚举类")]
    channels: Annotated[
        list[str], Field(..., description="通知渠道,参见 NotificationChannelEnum 枚举类")
    ]
    sms_template_code: Annotated[
        str | None,
        Field(None, description="短信模板编码,选择SMS渠道时必填", validate_default=True),
    ]
    mail_account_id: Annotated[
        SnowflakeIdInput | None,
        Field(None, description="邮箱账号编号,选择MAIL渠道时必填", validate_default=True),
    ]
    content: Annotated[str, Field(..., description="通知内容")]
    publisher: Annotated[str, Field(..., description="发布人")]
    status: Annotated[int, Field(..., description="通知状态，参见 StatusEnum 枚举类")]
    model_config = {
        "json_schema_extra": {
            "examples": [
                {
                    "id": "1024",
                    "title": "系统升级通知",
                    "type": 1,
                    "userType": 1,
                    "channels": ["INTERNAL", "MAIL"],
                    "mailAccountId": "101",
                    "content": "系统将于今晚22:00-23:00进行升级维护",
                    "status": 0,
                    "publisher": "渡山源码",
                }
            ]
        }
    }

    @field_validator("title", mode="before")
    @classmethod
    def _validate_title(cls, v: Any) -> Any:
        validate_field(
            "validation.system.notice_title_required",
            NotEmpty.require_not_empty,
            field_name="title",
            value=v,
            error_msg="通知标题不能为空",
        )
        validate_field(
            "validation.system.notice_title_length",
            Size.require_size,
            field_name="title",
            value=v,
            min_length=0,
            max_length=50,
            error_msg="通知标题不能超过50个字符",
        )
        return v

    @field_validator("type", mode="before")
    @classmethod
    def _validate_type(cls, v: Any) -> Any:
        validate_field(
            "validation.system.notice_type_required",
            NotNull.require_not_null,
            field_name="type",
            value=v,
            error_msg="通知类型不能为空",
        )
        validate_field(
            "validation.system.notice_type_invalid",
            InEnum.require_in_enum,
            field_name="type",
            value=v,
            enum_class=NoticeTypeEnum,
            error_msg="通知类型必须在指定范围",
        )
        return v

    @field_validator("user_type", mode="before")
    @classmethod
    def _validate_user_type(cls, v: Any) -> Any:
        validate_field(
            "validation.system.user_type_required",
            NotNull.require_not_null,
            field_name="user_type",
            value=v,
            error_msg="用户类型不能为空",
        )
        validate_field(
            "validation.system.user_type_invalid",
            InEnum.require_in_enum,
            field_name="user_type",
            value=v,
            enum_class=UserTypeEnum,
            error_msg="用户类型必须在指定范围",
        )
        if v not in cls.ALLOWED_USER_TYPES:
            raise PydanticCustomError(
                "validation.system.notice_user_type", "用户类型仅支持会员和管理员"
            )
        return v

    @field_validator("channels", mode="before")
    @classmethod
    def _validate_channels(cls, v: Any) -> Any:
        validate_field(
            "validation.system.notice_channels_required",
            NotEmpty.require_not_empty,
            field_name="channels",
            value=v,
            error_msg="通知渠道不能为空",
        )
        if not isinstance(v, list):
            raise PydanticCustomError(
                "validation.system.notice_channels_list", "通知渠道必须为列表"
            )
        seen: set[str] = set()
        for channel in v:
            validate_field(
                "validation.system.notice_channel_invalid",
                InEnum.require_in_enum,
                field_name="channel",
                value=channel,
                enum_class=NotificationChannelEnum,
                error_msg="通知渠道必须在指定范围",
            )
            if channel not in cls.SUPPORTED_CHANNELS:
                raise PydanticCustomError(
                    "validation.system.channel_unsupported",
                    f"通知渠道暂不支持：{channel}",
                    {"args": (channel,)},
                )
            if channel in seen:
                raise PydanticCustomError(
                    "validation.system.channel_duplicate",
                    f"通知渠道不能重复：{channel}",
                    {"args": (channel,)},
                )
            seen.add(channel)
        return v

    @field_validator("sms_template_code", mode="after")
    @classmethod
    def _validate_sms_template_code(cls, v: str | None, info: ValidationInfo) -> str | None:
        if "channels" in info.data and NotificationChannelEnum.SMS.code in info.data["channels"]:
            if v is None or not v.strip():
                raise PydanticCustomError(
                    "validation.system.notice_sms_template_required",
                    "选择短信渠道时，短信模板编码不能为空",
                )
            return v.strip()
        if v is not None:
            stripped = v.strip()
            return stripped if stripped else None
        return v

    @field_validator("mail_account_id", mode="after")
    @classmethod
    def _validate_mail_account_id(cls, v: int | None, info: ValidationInfo) -> int | None:
        if (
            "channels" in info.data
            and NotificationChannelEnum.MAIL.code in info.data["channels"]
            and v is None
        ):
            raise PydanticCustomError(
                "validation.system.notice_mail_account_required",
                "选择邮件渠道时，邮箱账号编号不能为空",
            )
        return v

    @field_validator("publisher", mode="before")
    @classmethod
    def _validate_publisher(cls, v: Any) -> Any:
        validate_field(
            "validation.system.publisher_required",
            NotBlank.require_not_blank,
            field_name="publisher",
            value=v,
            error_msg="发布人不能为空",
        )
        validate_field(
            "validation.system.publisher_length",
            Size.require_size,
            field_name="publisher",
            value=v,
            min_length=0,
            max_length=64,
            error_msg="发布人不能超过64个字符",
        )
        return v

    @field_validator("status", mode="before")
    @classmethod
    def _validate_status(cls, v: Any) -> Any:
        validate_field(
            "validation.system.notice_status_required",
            NotNull.require_not_null,
            field_name="status",
            value=v,
            error_msg="通知状态不能为空",
        )
        validate_field(
            "validation.system.notice_status_invalid",
            InEnum.require_in_enum,
            field_name="status",
            value=v,
            enum_class=StatusEnum,
            error_msg="通知状态必须在指定范围",
        )
        return v
