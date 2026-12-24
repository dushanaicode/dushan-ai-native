from typing import Annotated

from pydantic import Field

from framework.common.schemas.request import IdReqVO


class MemberUserForceLogoutReqVO(IdReqVO):
    """管理后台 - 强制退出会员的单个会话族。"""

    family_id: Annotated[str, Field(min_length=1, max_length=64, description="会话族编号")]
