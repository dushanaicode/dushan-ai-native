from typing import Annotated

from pydantic import Field

from framework.common.schemas import BaseDTO


class MemberUserLevelUpdateReqDTO(BaseDTO):
    """后台调整会员等级跨模块请求 DTO。"""

    user_id: Annotated[int, Field(..., description="会员用户编号")]
    level_id: Annotated[
        int | None, Field(default=None, description="目标等级编号；为空表示取消会员等级")
    ]
    reason: Annotated[str, Field(..., min_length=1, max_length=255, description="调整原因")]
