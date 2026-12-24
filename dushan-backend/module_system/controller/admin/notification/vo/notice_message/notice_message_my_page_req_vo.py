from typing import Annotated

from pydantic import Field, field_validator

from framework.common.contracts import DateTimeRangeInput
from framework.common.page import PageQuery
from framework.common.validator import InEnum, validate_field
from module_system.definitions.enums.notification.notice_type_enum import NoticeTypeEnum


class NoticeMessageMyPageReqVO(PageQuery):
    """管理后台 - 我的站内信分页列表 Request VO"""

    read_status: Annotated[bool | None, Field(None, description="是否已读")]
    create_time: Annotated[DateTimeRangeInput | None, Field(None, description="创建时间")]
    notice_title: Annotated[str | None, Field(None, description="通知标题")]
    notice_type: Annotated[
        int | None, Field(None, description="通知类型，参见 NoticeTypeEnum 枚举类")
    ]
    model_config = {
        "json_schema_extra": {
            "examples": [
                {
                    "readStatus": True,
                    "createTime": ["2020-05-20T05:20:00Z", "2023-01-31T23:59:59Z"],
                    "pageNo": 1,
                    "pageSize": 10,
                }
            ]
        }
    }

    @field_validator("notice_type", mode="after")
    @classmethod
    def _validate_notice_type(cls, v: int | None) -> int | None:
        if v is not None:
            validate_field(
                "validation.system.notice_type_invalid",
                InEnum.require_in_enum,
                field_name="notice_type",
                value=v,
                enum_class=NoticeTypeEnum,
                error_msg="通知类型必须在指定范围",
            )
        return v
