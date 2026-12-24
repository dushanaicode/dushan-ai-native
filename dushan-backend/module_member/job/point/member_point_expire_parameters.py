from pydantic import Field

from framework.common.schemas import BaseBO


class MemberPointExpireParameters(BaseBO):
    """会员积分过期清理任务参数。"""

    batch_size: int = Field(default=500, ge=1, le=5000, description="单批处理的到期积分记录上限")
