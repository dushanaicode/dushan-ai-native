from datetime import datetime
from typing import Annotated

from pydantic import Field, computed_field

from framework.common.contracts import SnowflakeIdStr
from framework.common.schemas import BaseVO
from module_member.definitions.enums.point.member_point_biz_type_enum import (
    MemberPointBizTypeEnum,
)


class AppMemberPointRecordRespVO(BaseVO):
    """用户 App - 会员积分记录 Response VO。"""

    id: Annotated[SnowflakeIdStr, Field(..., description="编号")]
    biz_type: Annotated[int, Field(..., description="业务类型，参见 MemberPointBizTypeEnum")]
    title: Annotated[str, Field(..., description="积分标题")]
    description: Annotated[str | None, Field(default=None, description="积分描述")]
    point: Annotated[int, Field(..., description="变动积分")]
    create_time: Annotated[datetime, Field(..., description="发生时间")]

    @computed_field
    @property
    def is_default_title(self) -> bool:
        """只有该业务的默认标题可翻译，自定义标题和历史业务仍展示原文。"""
        biz_type = MemberPointBizTypeEnum.get_by_code(self.biz_type)
        return biz_type is not None and self.title == biz_type.label
