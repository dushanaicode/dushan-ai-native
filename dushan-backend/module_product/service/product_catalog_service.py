from typing import Protocol, runtime_checkable

from framework.common.page import PageResult
from module_product.controller.admin.vo.spu_detail_resp_vo import SpuDetailRespVO
from module_product.controller.admin.vo.spu_page_req_vo import SpuPageReqVO
from module_product.controller.admin.vo.spu_resp_vo import SpuRespVO
from module_product.controller.app.vo.public_category_resp_vo import PublicCategoryRespVO
from module_product.controller.app.vo.public_spu_detail_resp_vo import PublicSpuDetailRespVO
from module_product.controller.app.vo.public_spu_page_req_vo import PublicSpuPageReqVO
from module_product.controller.app.vo.public_spu_resp_vo import PublicSpuRespVO


@runtime_checkable
class ProductCatalogService(Protocol):
    async def page_spu(self, req: SpuPageReqVO) -> PageResult[SpuRespVO]: ...

    async def get_spu(self, identifier: int) -> SpuDetailRespVO: ...

    async def category_tree(self) -> list[PublicCategoryRespVO]: ...

    async def public_page(self, req: PublicSpuPageReqVO) -> PageResult[PublicSpuRespVO]: ...

    async def public_detail(self, identifier: int) -> PublicSpuDetailRespVO: ...
