from datetime import datetime
from typing import Annotated

from pydantic import Field

from framework.common.contracts import SnowflakeIdStr
from framework.common.schemas import BaseVO


class MemberUserPointAdjustmentRespVO(BaseVO):
    """管理后台 - 会员积分调账业务键查询结果 Response VO。"""

    settled: Annotated[bool, Field(..., description="该业务键是否已落账")]
    biz_id: Annotated[str, Field(..., description="调账幂等业务键")]
    record_id: Annotated[SnowflakeIdStr | None, Field(default=None, description="积分流水编号")]
    user_id: Annotated[SnowflakeIdStr | None, Field(default=None, description="会员用户编号")]
    action: Annotated[int | None, Field(default=None, description="积分动作")]
    point: Annotated[int | None, Field(default=None, description="变动积分")]
    total_point: Annotated[int | None, Field(default=None, description="变动后积分余额")]
    create_time: Annotated[datetime | None, Field(default=None, description="落账时间")]
