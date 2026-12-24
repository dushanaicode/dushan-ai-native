from typing import Annotated

from pydantic import Field, field_validator

from framework.common.page import PageQuery
from framework.common.validator import InEnum, validate_field
from module_system.definitions.enums.announcement.announcement_category_enum import (
    AnnouncementCategoryEnum,
)


class AppAnnouncementPageReqVO(PageQuery):
    """用户 App - 通知公告分页 Request VO"""

    title: Annotated[str | None, Field(None, max_length=100, description="公告标题，模糊匹配")]
    category: Annotated[
        int | None, Field(None, description="公告类别，参见 AnnouncementCategoryEnum 枚举类")
    ]

    @field_validator("category", mode="after")
    @classmethod
    def _validate_category(cls, v: int | None) -> int | None:
        if v is not None:
            validate_field(
                "validation.system.announcement_category_invalid",
                InEnum.require_in_enum,
                field_name="category",
                value=v,
                enum_class=AnnouncementCategoryEnum,
                error_msg="类别必须在指定范围",
            )
        return v
