from typing import Annotated

from pydantic import Field

from framework.common.schemas import BaseVO


class AppMemberLevelRespVO(BaseVO):
    """用户 App - 会员等级 Response VO。"""

    name: Annotated[str, Field(..., description="等级名称")]
    level: Annotated[int, Field(..., description="等级序号")]
    experience: Annotated[int, Field(..., description="升级所需经验")]
    discount_percent: Annotated[int, Field(..., description="享受折扣（0-100）")]
    icon: Annotated[str | None, Field(default=None, description="等级图标")]
    background_url: Annotated[str | None, Field(default=None, description="等级背景图")]
