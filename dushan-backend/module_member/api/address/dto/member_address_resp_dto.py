from typing import Annotated

from pydantic import Field

from framework.common.schemas import BaseDTO


class MemberAddressRespDTO(BaseDTO):
    """会员收件地址跨模块 Response DTO。"""

    id: Annotated[int, Field(..., description="地址编号")]
    user_id: Annotated[int, Field(..., description="会员用户编号")]
    name: Annotated[str, Field(..., description="收件人名称")]
    mobile: Annotated[str, Field(..., description="手机号")]
    area_id: Annotated[int, Field(..., description="地区编号")]
    detail_address: Annotated[str, Field(..., description="收件详细地址")]
    default_status: Annotated[bool, Field(..., description="是否默认地址")]
