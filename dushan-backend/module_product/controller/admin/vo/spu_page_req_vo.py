from typing import Annotated

from pydantic import Field

from module_product.controller.app.vo.public_spu_page_req_vo import PublicSpuPageReqVO


class SpuPageReqVO(PublicSpuPageReqVO):
    status: Annotated[int, Field(ge=0, le=1)] | None = Field(
        default=None, description="状态，参见 ProductStatusEnum"
    )
