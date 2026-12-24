from typing import Annotated

from pydantic import Field

from framework.common.schemas import BaseDTO


class MemberPointAccountRespDTO(BaseDTO):
    """会员积分账户跨模块响应 DTO。"""

    user_id: Annotated[int, Field(..., description="会员用户编号")]
    balance: Annotated[int, Field(..., description="当前可用积分余额")]
    total_earned: Annotated[int, Field(..., description="累计获得积分")]
    total_used: Annotated[int, Field(..., description="累计使用积分")]
    total_expired: Annotated[int, Field(..., description="累计过期积分")]
    frozen: Annotated[int, Field(..., description="当前冻结积分")]
