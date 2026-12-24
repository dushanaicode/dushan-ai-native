from typing import Annotated

from pydantic import Field

from framework.common.contracts import SnowflakeIdStr
from framework.common.schemas import BaseVO
from module_member.definitions.enums.config.member_point_expire_type_enum import (
    MemberPointExpireTypeEnum,
)


class MemberConfigRespVO(BaseVO):
    """管理后台 - 会员积分配置 Response VO。"""

    id: Annotated[SnowflakeIdStr | None, Field(default=None, description="配置编号")]
    point_trade_deduct_enable: Annotated[bool, Field(default=False, description="积分抵扣开关")]
    point_trade_deduct_unit_price: Annotated[
        int, Field(default=0, description="1 积分抵扣金额（单位：分）")
    ]
    point_trade_deduct_max_price: Annotated[
        int, Field(default=0, description="单笔积分抵扣上限（单位：分）")
    ]
    point_trade_give_point: Annotated[int, Field(default=0, description="消费 1 元赠送积分数量")]
    point_expire_type: Annotated[
        int,
        Field(
            default=MemberPointExpireTypeEnum.NEVER.code,
            description="积分过期策略，参见 MemberPointExpireTypeEnum",
        ),
    ]
    point_expire_value: Annotated[
        int, Field(default=0, description="积分过期数值（固定天数或固定月数）")
    ]
    deletion_retention_days: Annotated[
        int, Field(default=180, ge=180, description="注销后保留天数")
    ]
