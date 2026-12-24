from module_product.controller.admin.vo.spu_info_resp_vo import SpuInfoRespVO


class PublicSpuRespVO(SpuInfoRespVO):
    cover_url: str
    in_stock: bool
