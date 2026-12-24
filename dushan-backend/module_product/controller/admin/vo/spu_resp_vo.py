from pydantic import Field

from module_product.controller.admin.vo.spu_info_resp_vo import SpuInfoRespVO


class SpuRespVO(SpuInfoRespVO):
    version: int
    sort: int
    status: int = Field(description="状态，参见 ProductStatusEnum")
    cover_url: str | None
    sku_count: int
    total_stock: int
    reserved_stock: int
    available_stock: int
