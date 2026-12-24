from typing import Annotated

from pydantic import Field

from framework.common.schemas import BaseDTO


class MemberLevelRespDTO(BaseDTO):
    """会员等级跨模块响应 DTO。"""

    id: Annotated[int, Field(..., description="等级编号")]
    name: Annotated[str, Field(..., description="等级名称")]
    level: Annotated[int, Field(..., description="等级序号")]
    experience: Annotated[int, Field(..., description="升级所需经验")]
    discount_percent: Annotated[int, Field(..., description="享受折扣百分比")]
    icon: Annotated[str | None, Field(default=None, description="等级图标")]
    background_url: Annotated[str | None, Field(default=None, description="等级背景图")]
    status: Annotated[int, Field(..., description="状态，参见 StatusEnum")]
