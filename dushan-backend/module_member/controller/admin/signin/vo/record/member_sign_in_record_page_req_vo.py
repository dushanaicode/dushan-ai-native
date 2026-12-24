from datetime import date
from typing import Annotated, Any

from pydantic import Field, field_validator
from pydantic_core import PydanticCustomError

from framework.common.contracts import DateTimeRangeInput, SnowflakeIdInput
from framework.common.page import PageQuery


class MemberSignInRecordPageReqVO(PageQuery):
    """管理后台 - 签到记录分页 Request VO。"""

    nickname: Annotated[str | None, Field(default=None, description="会员昵称，模糊匹配")]
    day: Annotated[int | None, Field(default=None, ge=1, description="连续第几天签到")]
    user_id: Annotated[SnowflakeIdInput | None, Field(default=None, description="会员用户编号")]
    sign_date: Annotated[
        tuple[date, date] | None,
        Field(default=None, exclude=True, description="签到日期闭区间"),
    ]
    create_time: Annotated[
        DateTimeRangeInput | None, Field(default=None, exclude=True, description="签到时间范围")
    ]

    @field_validator("day", mode="before")
    @classmethod
    def _reject_bool_day(cls, value: Any) -> Any:
        if isinstance(value, bool):
            raise PydanticCustomError(
                "validation.member.check_in_days_boolean", "签到天数不能使用布尔值"
            )
        return value

    @field_validator("sign_date", mode="after")
    @classmethod
    def _validate_sign_date_range(cls, value: tuple[date, date] | None) -> tuple[date, date] | None:
        if value is not None and value[0] > value[1]:
            raise PydanticCustomError(
                "validation.member.check_in_range", "开始签到日期不能晚于结束签到日期"
            )
        return value
