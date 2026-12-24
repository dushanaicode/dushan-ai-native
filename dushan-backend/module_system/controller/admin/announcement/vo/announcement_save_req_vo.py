from datetime import datetime, timezone
from typing import Annotated, Any

from pydantic import Field, ValidationInfo, field_validator
from pydantic_core import PydanticCustomError

from framework.common.contracts import (
    SnowflakeIdInput,
)
from framework.common.schemas import BaseRequestVO
from framework.common.validator import InEnum, NotEmpty, NotNull, Size, validate_field
from module_system.definitions.enums.announcement.announcement_category_enum import (
    AnnouncementCategoryEnum,
)
from module_system.definitions.enums.announcement.announcement_status_enum import (
    AnnouncementStatusEnum,
)
from module_system.definitions.enums.announcement.announcement_visible_scope_enum import (
    AnnouncementVisibleScopeEnum,
)


class AnnouncementSaveReqVO(BaseRequestVO):
    """管理后台 - 公告创建/修改 Request VO"""

    id: Annotated[SnowflakeIdInput | None, Field(None, description="公告编号")]
    title: Annotated[str, Field(..., description="公告标题")]
    content: Annotated[str, Field(..., description="公告内容")]
    is_top: Annotated[bool, Field(False, description="是否置顶")]
    status: Annotated[
        int,
        Field(
            ...,
            description="状态，保存只接受草稿，已发布的公告不能直接修改，参见 AnnouncementStatusEnum 枚举类",
        ),
    ]
    sort: Annotated[int, Field(0, description="排序序号（数值越小越靠前）")]
    publisher: Annotated[str, Field(..., min_length=1, max_length=64, description="发布人")]
    category: Annotated[int, Field(..., description="类别，参见 AnnouncementCategoryEnum 枚举类")]
    visible_scope: Annotated[
        int,
        Field(
            AnnouncementVisibleScopeEnum.ADMIN.code,
            description="可见范围，参见 AnnouncementVisibleScopeEnum 枚举类",
        ),
    ]
    publish_time: Annotated[datetime | None, Field(None, description="发布时间")]
    expire_time: Annotated[datetime | None, Field(None, description="过期时间")]
    model_config = {
        "json_schema_extra": {
            "examples": [
                {
                    "id": "1024",
                    "title": "系统升级通知",
                    "content": "系统将于2023年10月1日进行升级，届时将暂停服务2小时",
                    "isTop": True,
                    "status": 0,
                    "sort": 0,
                    "publisher": "渡山",
                    "category": 1,
                    "visibleScope": 2,
                    "publishTime": "2023-10-01T08:00:00Z",
                    "expireTime": "2023-10-10T08:00:00Z",
                }
            ]
        }
    }

    @field_validator("title", mode="before")
    @classmethod
    def _validate_title(cls, v: Any) -> Any:
        validate_field(
            "validation.system.announcement_title_required",
            NotEmpty.require_not_empty,
            field_name="title",
            value=v,
            error_msg="公告标题不能为空",
        )
        validate_field(
            "validation.system.announcement_title_length",
            Size.require_size,
            field_name="title",
            value=v,
            min_length=0,
            max_length=100,
            error_msg="公告标题不能超过100个字符",
        )
        return v

    @field_validator("content", mode="before")
    @classmethod
    def _validate_content(cls, v: Any) -> Any:
        validate_field(
            "validation.system.announcement_content_required",
            NotEmpty.require_not_empty,
            field_name="content",
            value=v,
            error_msg="公告内容不能为空",
        )
        return v

    @field_validator("status", mode="before")
    @classmethod
    def _validate_status(cls, v: Any) -> Any:
        validate_field(
            "validation.system.announcement_status_required",
            NotNull.require_not_null,
            field_name="status",
            value=v,
            error_msg="公告状态不能为空",
        )
        validate_field(
            "validation.system.announcement_status_invalid",
            InEnum.require_in_enum,
            field_name="status",
            value=v,
            enum_class=AnnouncementStatusEnum,
            error_msg="公告状态必须在指定范围内",
        )
        if v != AnnouncementStatusEnum.DRAFT.code:
            raise PydanticCustomError(
                "validation.system.announcement_draft_only",
                "公告保存仅允许草稿状态，发布或定时发布请使用专用状态接口",
            )
        return v

    @field_validator("category", mode="before")
    @classmethod
    def _validate_category(cls, v: Any) -> Any:
        validate_field(
            "validation.system.announcement_category_required",
            NotNull.require_not_null,
            field_name="category",
            value=v,
            error_msg="公告类别不能为空",
        )
        validate_field(
            "validation.system.announcement_category_range",
            InEnum.require_in_enum,
            field_name="category",
            value=v,
            enum_class=AnnouncementCategoryEnum,
            error_msg="公告类别必须在指定范围内",
        )
        return v

    @field_validator("visible_scope", mode="before")
    @classmethod
    def _validate_visible_scope(cls, v: Any) -> Any:
        validate_field(
            "validation.system.visibility_required",
            NotNull.require_not_null,
            field_name="visible_scope",
            value=v,
            error_msg="可见范围不能为空",
        )
        validate_field(
            "validation.system.visibility_range",
            InEnum.require_in_enum,
            field_name="visible_scope",
            value=v,
            enum_class=AnnouncementVisibleScopeEnum,
            error_msg="可见范围必须在指定范围内",
        )
        return v

    @field_validator("expire_time", mode="after")
    @classmethod
    def _validate_expire_time(cls, v: datetime | None, info: ValidationInfo) -> datetime | None:
        publish_time = info.data.get("publish_time")
        if v is not None and publish_time is not None:
            expire_utc = (
                v.replace(tzinfo=timezone.utc) if v.tzinfo is None else v.astimezone(timezone.utc)
            )
            publish_utc = (
                publish_time.replace(tzinfo=timezone.utc)
                if publish_time.tzinfo is None
                else publish_time.astimezone(timezone.utc)
            )
            if expire_utc < publish_utc:
                raise PydanticCustomError(
                    "validation.system.expiry_before_publish", "过期时间不能早于发布时间"
                )
        return v
